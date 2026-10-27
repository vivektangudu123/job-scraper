import "server-only";

import { JobStatus, ScrapedJobStatus } from "@/generated/prisma/enums";
import { formatDateTime } from "@/lib/dates";
import { prisma } from "@/lib/prisma";
import { lastKnownTimeZone } from "@/lib/time-zone";

// What the Review screen shows (SCR-1): postings the daily scraper found,
// waiting for a person to approve a draft, and the drafts waiting for a
// second look. Nothing here is sent.

export type ReviewJobView = {
  id: string;
  title: string;
  company: string;
  /** "Bengaluru · ₹18–25 L · LinkedIn" */
  facts: string;
  source: string;
  sourceName: string;
  url: string;
  /** "Posted 2 days ago · found today at 08:30 · for vivek" */
  origin: string;
  matchedQuery: string;
  experienceReason: string;
  description: string;
  error: string | null;
  applicationId: string | null;
  /** A draft being written, while one is queued or running. */
  draftJobId: string | null;
  status: ScrapedJobStatus;
  foundAt: string;
};

export type ReviewView = {
  /** New postings, and drafts still being written. */
  pending: ReviewJobView[];
  /** Drafts ready for a second look. */
  drafted: ReviewJobView[];
  counts: { pending: number; drafted: number; approved: number; rejected: number };
  lastFound: string | null;
  /** "vivek" when every posting came from one profile, else "3 profiles". */
  profile: string | null;
};

/** The Review item's badge: postings and drafts waiting for a look. */
export async function countReviewQueue(): Promise<number> {
  return prisma.scrapedJob.count({ where: { status: { in: [ScrapedJobStatus.PENDING, ScrapedJobStatus.DRAFTING, ScrapedJobStatus.DRAFTED] } } });
}

const posted = (date: Date | null, now: Date) => {
  if (!date) return "";
  const days = Math.floor((now.getTime() - date.getTime()) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 7) return `${days} days ago`;
  return date.toISOString().slice(0, 10);
};

export async function loadReviewView(now = new Date()): Promise<ReviewView> {
  const timeZone = await lastKnownTimeZone();
  const [rows, groups, draftJobs] = await Promise.all([
    prisma.scrapedJob.findMany({
      where: { status: { in: [ScrapedJobStatus.PENDING, ScrapedJobStatus.DRAFTING, ScrapedJobStatus.DRAFTED] } },
      orderBy: { createdAt: "desc" },
    }),
    prisma.scrapedJob.groupBy({ by: ["status"], _count: { _all: true } }),
    prisma.job.findMany({
      where: { type: "scraped-draft", status: { in: [JobStatus.QUEUED, JobStatus.RUNNING] } },
      select: { id: true, key: true },
    }),
  ]);
  const draftJob = new Map(draftJobs.map((job) => [job.key?.replace(/^scraped-job:/, ""), job.id]));
  const counts = { pending: 0, drafted: 0, approved: 0, rejected: 0 };
  for (const group of groups) {
    if (group.status === ScrapedJobStatus.PENDING || group.status === ScrapedJobStatus.DRAFTING) counts.pending += group._count._all;
    else if (group.status === ScrapedJobStatus.DRAFTED) counts.drafted += group._count._all;
    else if (group.status === ScrapedJobStatus.APPROVED) counts.approved += group._count._all;
    else counts.rejected += group._count._all;
  }

  const profiles = [...new Set(rows.map((row) => row.profile).filter(Boolean))];
  const view = (row: (typeof rows)[number]): ReviewJobView => ({
    id: row.id,
    title: row.title.trim() || "Untitled posting",
    company: row.company.trim(),
    facts: [row.location, row.salary, row.sourceName || row.source].filter(Boolean).join(" · "),
    source: row.source,
    sourceName: row.sourceName || row.source,
    url: row.url,
    origin: [
      row.postedAt ? `Posted ${posted(row.postedAt, now)}` : "",
      `found ${formatDateTime(row.createdAt, timeZone, now)}`,
      row.profile ? `for ${row.profile}` : "",
    ]
      .filter(Boolean)
      .join(" · "),
    matchedQuery: row.matchedQuery,
    experienceReason: row.experienceReason,
    description: row.description,
    error: row.error,
    applicationId: row.applicationId,
    draftJobId: draftJob.get(row.id) ?? null,
    status: row.status,
    foundAt: formatDateTime(row.createdAt, timeZone, now),
  });

  const pending = rows.filter((row) => row.status !== ScrapedJobStatus.DRAFTED).map(view);
  const drafted = rows.filter((row) => row.status === ScrapedJobStatus.DRAFTED).map(view);
  return {
    pending,
    drafted,
    counts,
    lastFound: rows[0] ? formatDateTime(rows[0].createdAt, timeZone, now) : null,
    profile: profiles.length === 0 ? null : profiles.length === 1 ? profiles[0] : `${profiles.length} profiles`,
  };
}
