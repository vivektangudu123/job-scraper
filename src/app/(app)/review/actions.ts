"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";

import { ScrapedJobStatus } from "@/generated/prisma/enums";
import { action, ActionError } from "@/lib/action";
import { findUnfinishedJobs, startJob } from "@/lib/jobs/runner";
import { prisma } from "@/lib/prisma";
import { approveScrapedJob, rejectScrapedJob, rejectScrapedJobs, scrapedDraftJob, scrapedDraftJobKey } from "@/lib/scraper/draft";

// The Review screen's actions (SCR-1). Every one needs a person: the scraper
// only fills the queue, and nothing is sent from here.

const id = z.string().min(1).max(100);

/** Every screen a scraped draft shows on, or leaves. */
function revalidateReview() {
  revalidatePath("/review");
  revalidatePath("/applications");
  revalidatePath("/");
}

/**
 * Approve the posting and write a draft: the AI reads it and writes the
 * resume and cover letter in the background. The draft comes back to this
 * screen for a second look.
 */
export const prepareScrapedDraft = action(z.object({ scrapedJobId: id }), async ({ scrapedJobId }) => {
  const scraped = await prisma.scrapedJob.findUnique({ where: { id: scrapedJobId }, select: { status: true, applicationId: true } });
  if (!scraped) throw new ActionError("That posting is no longer in the review queue.");
  if (scraped.status === ScrapedJobStatus.DRAFTED && scraped.applicationId) return { jobId: null, applicationId: scraped.applicationId };
  const [unfinished] = await findUnfinishedJobs(scrapedDraftJobKey(scrapedJobId));
  if (unfinished) return { jobId: unfinished.id, applicationId: null };
  if (scraped.status !== ScrapedJobStatus.PENDING) throw new ActionError("That posting is no longer waiting for a draft.");
  const jobId = await startJob(scrapedDraftJob, { scrapedJobId }, { key: scrapedDraftJobKey(scrapedJobId) });
  revalidatePath("/review");
  return { jobId, applicationId: null };
});

/** Approve the draft: it joins Applications as a Draft. Nothing is sent. */
export const approveScrapedDraft = action(z.object({ scrapedJobId: id }), async ({ scrapedJobId }, { toast }) => {
  const applicationId = await approveScrapedJob(scrapedJobId);
  revalidateReview();
  toast("Added to Applications as a draft. Nothing has been sent.");
  return { applicationId };
});

/** Reject a posting or its draft; the same posting won't come back. */
export const rejectScrapedPosting = action(z.object({ scrapedJobId: id }), async ({ scrapedJobId }) => {
  await rejectScrapedJob(scrapedJobId);
  revalidateReview();
  return null;
});

/** Reject several postings at once (e.g. "Reject shown" after filtering). */
export const rejectScrapedPostings = action(
  z.object({ scrapedJobIds: z.array(id).min(1).max(500) }),
  async ({ scrapedJobIds }, { toast }) => {
    const count = await rejectScrapedJobs(scrapedJobIds);
    revalidateReview();
    toast(count === 1 ? "Rejected 1 posting." : `Rejected ${count} postings. They won't come back.`);
    return { rejected: count };
  },
);
