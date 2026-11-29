import "server-only";

import { z } from "zod";

import type { Prisma } from "@/generated/prisma/client";
import { ScrapedJobStatus } from "@/generated/prisma/enums";
import { ActionError } from "@/lib/action";
import { AiError } from "@/lib/ai/errors";
import { createApplicationFromDocuments, type ApplicationDetails } from "@/lib/application-create";
import type { Extracted } from "@/lib/application-data";
import { readPostingJob } from "@/lib/jobs/read-posting";
import { cancelJob, defineJob, findUnfinishedJobs, type JobContext } from "@/lib/jobs/runner";
import { writeDocumentsJob } from "@/lib/jobs/write-documents";
import { logServerError } from "@/lib/log";
import { fetchPosting } from "@/lib/posting-fetch";
import { postingText } from "@/lib/job-search/search";
import { prisma } from "@/lib/prisma";
import { loadSettings } from "@/lib/settings-data";

// A scraped posting's draft (SCR-1): the person approves the posting on
// Review first; then the AI reads it and writes the resume and cover letter,
// which wait on Review again until they're approved. Nothing is ever sent.

/** The key of a scraped posting's draft job, so a second click finds the one under way. */
export const scrapedDraftJobKey = (scrapedJobId: string) => `scraped-job:${scrapedJobId}`;

/** A posting needs enough text to write from; below this, Dossier fetches the page. */
const ENOUGH_TEXT = 400;

/** The application's details from what was read, as New application fills them in. */
function detailsFrom(extracted: Extracted): ApplicationDetails {
  return {
    title: extracted.title ?? [extracted.role, extracted.company].filter(Boolean).join(" · "),
    company: extracted.company ?? "",
    role: extracted.role ?? "",
    location: extracted.location ?? "",
    mode: extracted.mode ?? "",
    salary: extracted.salary ?? "",
    deadline: extracted.deadline ?? "",
  };
}

/**
 * Writes a scraped posting's draft. The posting is claimed first
 * (PENDING → DRAFTING), so a retry or a second click can't make two; a
 * failure sends it back to PENDING with the error to show.
 */
export async function draftScrapedJob(scrapedJobId: string, context: JobContext): Promise<string> {
  const scraped = await prisma.scrapedJob.findUnique({ where: { id: scrapedJobId } });
  if (!scraped) throw new ActionError("That posting is no longer in the review queue.");
  if (scraped.status === ScrapedJobStatus.DRAFTED && scraped.applicationId) return scraped.applicationId;

  const { count } = await prisma.scrapedJob.updateMany({
    where: { id: scrapedJobId, status: ScrapedJobStatus.PENDING },
    data: { status: ScrapedJobStatus.DRAFTING, error: null },
  });
  if (count === 0) throw new ActionError("That posting is no longer waiting for a draft.");

  const name = scraped.company || scraped.title || "the posting";
  try {
    let description = scraped.description;
    // The scraper often has only a snippet. The posting's own page has the
    // text the prompts need; a failure here is only fatal when there's none.
    if (description.trim().length < ENOUGH_TEXT && scraped.url) {
      await context.step(`Reading the posting from ${name}`);
      const page = await fetchPosting(scraped.url);
      if (page.ok) description = page.text;
      else if (!description.trim()) throw new ActionError(`${page.error} Open the posting and start an application by hand.`);
    }
    if (!description.trim()) throw new ActionError("That posting has no text to write from. Open it and start an application by hand.");

    const posting = postingText({
      title: scraped.title,
      company: scraped.company,
      place: scraped.location,
      remote: null,
      salary: scraped.salary,
      description,
    });

    await context.step(`Reading the posting from ${name}`);
    const reading = await readPostingJob.run({ posting }, context);
    await context.step(`Writing the draft for ${name}`);
    const settings = await loadSettings();
    const documents = await writeDocumentsJob.run(
      { readJobId: context.id, posting, extracted: reading.extracted, match: reading.match, tone: settings.defaultTone, note: "" },
      context,
    );
    // Keep the whole text, so a retry doesn't fetch it again.
    if (description !== scraped.description) {
      await prisma.scrapedJob.update({ where: { id: scrapedJobId }, data: { description } });
    }

    const applicationId = await createApplicationFromDocuments({
      reading: { posting, ...reading },
      documents,
      match: reading.match,
      details: detailsFrom(reading.extracted),
      postingUrl: scraped.url,
      tone: settings.defaultTone,
      note: "",
      claim: { kind: "scraped", scrapedJobId },
    });
    await prisma.job.updateMany({ where: { id: context.id }, data: { applicationId } });
    return applicationId;
  } catch (error) {
    const known = error instanceof AiError || error instanceof ActionError;
    const message = context.signal.aborted ? "Cancelled." : known ? error.message : "The draft couldn't be prepared. Try again.";
    await prisma.scrapedJob.updateMany({
      where: { id: scrapedJobId, status: ScrapedJobStatus.DRAFTING },
      data: { status: ScrapedJobStatus.PENDING, error: message },
    });
    if (!known && !context.signal.aborted) logServerError("scraped job draft", error);
    throw error;
  }
}

/** Prepares one scraped posting's draft in the background (SCR-1). */
export const scrapedDraftJob = defineJob({
  type: "scraped-draft",
  input: z.object({ scrapedJobId: z.string().min(1) }),
  result: z.object({ applicationId: z.string().min(1) }),
  run: async ({ scrapedJobId }, context) => ({ applicationId: await draftScrapedJob(scrapedJobId, context) }),
});

/**
 * Approve the draft: it becomes a normal Draft application, shown everywhere.
 * Nothing is sent; the person still sends it from the application.
 */
export async function approveScrapedJob(scrapedJobId: string): Promise<string> {
  const scraped = await prisma.scrapedJob.findUnique({ where: { id: scrapedJobId } });
  if (!scraped || scraped.status !== ScrapedJobStatus.DRAFTED || !scraped.applicationId) {
    throw new ActionError("That draft isn't ready to approve.");
  }
  const applicationId = scraped.applicationId;
  await prisma.$transaction([
    prisma.scrapedJob.update({ where: { id: scrapedJobId }, data: { status: ScrapedJobStatus.APPROVED, reviewedAt: new Date(), error: null } }),
    prisma.application.update({ where: { id: applicationId }, data: { awaitingReview: false } }),
  ]);
  return applicationId;
}

/**
 * What a rejected posting gives up, matching AgentCandidate's DISMISSED_TRIM:
 * keeps only dedupeKey, source, title, company and profile so the same posting
 * never comes back without keeping 100 KB descriptions in the database/backups.
 */
export const REJECTED_TRIM = {
  location: "",
  salary: "",
  postedAt: null,
  url: "",
  description: "",
  matchedQuery: "",
  experienceReason: "",
  error: null,
  applicationId: null,
} satisfies Prisma.ScrapedJobUncheckedUpdateInput;

/** After a restart, a scraped posting left DRAFTING has no job to finish it. */
export async function resetInterruptedScrapedDrafts(): Promise<number> {
  const { count } = await prisma.scrapedJob.updateMany({
    where: { status: ScrapedJobStatus.DRAFTING },
    data: { status: ScrapedJobStatus.PENDING, error: "Drafting was interrupted. Try again." },
  });
  return count;
}

/**
 * Reject a posting or its draft: its draft, if any, is deleted with its
 * documents, and the same posting won't come back from a later scrape.
 */
export async function rejectScrapedJob(scrapedJobId: string): Promise<void> {
  const scraped = await prisma.scrapedJob.findUnique({ where: { id: scrapedJobId } });
  if (!scraped) throw new ActionError("That posting is no longer in the review queue.");
  if (scraped.status === ScrapedJobStatus.APPROVED) throw new ActionError("That draft was approved: it's in Applications now.");

  for (const job of await findUnfinishedJobs(scrapedDraftJobKey(scrapedJobId))) await cancelJob(job.id);
  await prisma.$transaction(async (tx) => {
    // Locked, so a draft being created either lands first and is deleted here,
    // or finds it rejected and isn't made.
    await tx.$queryRaw`SELECT 1 FROM "ScrapedJob" WHERE id = ${scrapedJobId} FOR UPDATE`;
    const current = await tx.scrapedJob.findUniqueOrThrow({ where: { id: scrapedJobId }, select: { applicationId: true } });
    if (current.applicationId) await tx.application.deleteMany({ where: { id: current.applicationId } });
    await tx.scrapedJob.update({
      where: { id: scrapedJobId },
      data: { ...REJECTED_TRIM, status: ScrapedJobStatus.REJECTED, reviewedAt: new Date() },
    });
  });
}

/**
 * Rejects multiple pending/drafted scraped postings at once (e.g. "Reject shown"
 * on Review), skipping any that were already approved in the meantime.
 */
export async function rejectScrapedJobs(scrapedJobIds: string[]): Promise<number> {
  const uniqueIds = [...new Set(scrapedJobIds.filter(Boolean))];
  let rejected = 0;
  for (const id of uniqueIds) {
    const row = await prisma.scrapedJob.findUnique({ where: { id }, select: { status: true } });
    if (!row || row.status === ScrapedJobStatus.APPROVED || row.status === ScrapedJobStatus.REJECTED) continue;
    await rejectScrapedJob(id);
    rejected += 1;
  }
  return rejected;
}
