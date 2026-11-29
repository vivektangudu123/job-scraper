import "server-only";

import { createHash } from "node:crypto";

import { z } from "zod";

import { linkKey, safeLink } from "@/lib/job-search/search";
import { logServerError } from "@/lib/log";
import { prisma } from "@/lib/prisma";

// The daily scraper's inbox (SCR-1). The Python scraper (scraper/) posts the
// postings it found; they wait on Review until a person approves one. Nothing
// here starts AI work or writes an application: that's the human loop.

export const scrapedJobSchema = z.object({
  title: z.string().trim().max(500),
  company: z.string().trim().max(300).default(""),
  location: z.string().trim().max(300).default(""),
  url: z.string().trim().max(2000),
  source: z.string().trim().max(100).default(""),
  sourceName: z.string().trim().max(100).default(""),
  /** The source's own id, usually a hash of the link. */
  externalId: z.string().trim().max(500).default(""),
  /** ISO date, "YYYY-MM-DD", or empty; other wording is dropped. */
  postedAt: z.string().trim().max(100).nullable().optional(),
  salary: z.string().trim().max(200).default(""),
  description: z.string().max(100_000).default(""),
  matchedQuery: z.string().trim().max(500).default(""),
  experienceReason: z.string().trim().max(1000).default(""),
});

export const scrapePayloadSchema = z.object({
  /** The scraper profile, e.g. "vivek". */
  profile: z.string().trim().max(100).default(""),
  jobs: z.array(scrapedJobSchema).max(500),
});
export type ScrapePayload = z.output<typeof scrapePayloadSchema>;
export type ScrapedJobInput = z.output<typeof scrapedJobSchema>;

/** Lower case, letters and digits only, accents dropped: "Café GmbH" and "cafe gmbh" are the same. */
const normal = (value: string) =>
  value
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLocaleLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();

const LINKEDIN_VIEW = /^(?:[a-z]{2,3}\.)?linkedin\.com\/jobs\/view\/(?:[^/?#]*?-)?(\d{6,})(?:[/?#]|$)/i;

function canonicalLink(url: string): string {
  const key = linkKey(url);
  const linkedin = LINKEDIN_VIEW.exec(key);
  return linkedin ? `linkedin.com/jobs/view/${linkedin[1]}` : key;
}

/**
 * The same idea as the agent's dedupe key: the link without tracking
 * parameters, else company, title and place. It's what stops yesterday's
 * posting from coming back.
 */
export function scrapedDedupeKey(job: {
  url: string;
  company: string;
  title: string;
  location: string;
  externalId: string;
  profile?: string;
}): string {
  const link = canonicalLink(job.url);
  const facts = [job.company, job.title, job.location].map(normal);
  // Per profile: two people watching the same posting each get their own row.
  const who = job.profile ?? "";
  const basis = link
    ? `link:${who}:${link}`
    : facts.some(Boolean)
      ? `job:${who}:${facts.join("|")}`
      : `id:${who}:${job.externalId}`;
  return createHash("sha256").update(basis).digest("hex");
}

/** "2026-10-27", or a full ISO timestamp, at UTC midnight for a plain date; anything else is unknown. */
export function postedAtOf(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = /^(\d{4})-(\d{2})-(\d{2})/.exec(value.trim());
  if (!date) return null;
  const parsed = new Date(`${date[1]}-${date[2]}-${date[3]}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

export type IngestResult = { received: number; added: number; skipped: number; invalid: number };

/**
 * Adds the postings that are new to the queue. A posting already there (in
 * any state), or one an application was already made from, is skipped: a
 * rejected posting never comes back.
 */
export async function ingestScrapedJobs(payload: ScrapePayload): Promise<IngestResult> {
  const valid: (ScrapedJobInput & { dedupeKey: string; posted: Date | null; safeUrl: string })[] = [];
  let invalid = 0;
  for (const job of payload.jobs) {
    const url = safeLink(job.url);
    if (!job.title.trim() || !url) {
      invalid += 1;
      continue;
    }
    valid.push({ ...job, safeUrl: url, posted: postedAtOf(job.postedAt), dedupeKey: scrapedDedupeKey({ ...job, profile: payload.profile }) });
  }
  if (valid.length === 0) return { received: payload.jobs.length, added: 0, skipped: 0, invalid };

  // A posting an application was already made from is done, not new.
  const applications = await prisma.application.findMany({ where: { postingUrl: { not: "" } }, select: { postingUrl: true } });
  const appliedLinks = new Set(applications.map((application) => canonicalLink(application.postingUrl)).filter(Boolean));
  const existing = await prisma.scrapedJob.findMany({
    where: { dedupeKey: { in: valid.map((job) => job.dedupeKey) } },
    select: { dedupeKey: true },
  });
  const seen = new Set(existing.map((row) => row.dedupeKey));
  const fresh = valid.filter((job) => {
    const link = canonicalLink(job.safeUrl);
    if (seen.has(job.dedupeKey) || (link && appliedLinks.has(link))) {
      seen.add(job.dedupeKey);
      return false;
    }
    seen.add(job.dedupeKey);
    return true;
  });

  if (fresh.length > 0) {
    try {
      const { count } = await prisma.scrapedJob.createMany({
        data: fresh.map((job) => ({
          dedupeKey: job.dedupeKey,
          source: job.source,
          sourceName: job.sourceName || job.source,
          externalId: job.externalId || job.dedupeKey.slice(0, 16),
          title: job.title,
          company: job.company,
          location: job.location,
          salary: job.salary,
          postedAt: job.posted,
          url: job.safeUrl,
          description: job.description,
          matchedQuery: job.matchedQuery,
          experienceReason: job.experienceReason,
          profile: payload.profile,
        })),
        skipDuplicates: true,
      });
      return { received: payload.jobs.length, added: count, skipped: valid.length - count + (payload.jobs.length - valid.length), invalid };
    } catch (error) {
      logServerError("scraper ingest", error);
      throw error;
    }
  }

  return { received: payload.jobs.length, added: 0, skipped: payload.jobs.length, invalid };
}
