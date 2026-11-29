import { afterAll, beforeEach, describe, expect, it, vi } from "vitest";

import type { JobContext } from "@/lib/jobs/runner";
import { loadApplicationRows } from "@/lib/applications-data";
import { DEFAULT_SORT } from "@/lib/applications-list";
import { createTestClient, resetDatabase } from "@/test/db";

import { seedBuiltIns } from "../../../prisma/seed/built-ins";
import { MockProvider } from "../ai/providers/mock";

import {
  approveScrapedJob,
  draftScrapedJob,
  rejectScrapedJob,
  rejectScrapedJobs,
  resetInterruptedScrapedDrafts,
} from "./draft";
import { ingestScrapedJobs } from "./ingest";
import { loadReviewView } from "./view";

const db = vi.hoisted(() => ({ client: undefined as ReturnType<typeof createTestClient> | undefined }));
vi.mock("@/lib/prisma", async () => {
  const { createTestClient } = await import("@/test/db");
  db.client = createTestClient();
  return { prisma: db.client };
});
vi.mock("@/lib/profile-data", async () => {
  const { demoProfile } = await import("@/lib/demo-profile");
  return { loadProfile: async () => demoProfile() };
});
vi.mock("@/lib/ai", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/ai")>()),
  getAiProvider: async () =>
    new MockProvider({
      reply: (call) => {
        switch (call.json?.name) {
          case "extracted_posting":
            return {
              title: "Systems Engineer · Navi",
              company: "Navi",
              role: "Systems Engineer",
              location: "Bengaluru",
              mode: "On-site",
              salary: "",
              deadline: null,
              requirements: [{ text: "1+ years of C++ experience", kind: "skill", skill: "C++", years: 1, language: null }],
              asksForReferences: false,
              language: "English",
            };
          case "requirement_matches":
            return { matches: [{ requirement: 1, skill: "C++", language: null }] };
          case "tailored_resume":
            return { summary: "Systems engineer building low-latency C++ services.", roles: [], projects: [], skills: ["C++"], education: [] };
          case "cover_letter":
            return { recipient: "Navi · Engineering", greeting: "Dear Navi team,", paragraphs: [{ label: "Opening", text: "Excited to build low-latency systems." }], signOff: "Best regards," };
          default:
            throw new Error(`No answer for ${call.json?.name}`);
        }
      },
    }),
}));

const prisma = () => db.client!;
const context = (): JobContext => ({ id: "scraped-draft-job", step: async () => {}, signal: new AbortController().signal });

const longDescription =
  "Navi is hiring an entry-level C++ Systems Software Engineer in Bengaluru to build low-latency trading and payment pipelines. ".repeat(6);

beforeEach(async () => {
  await resetDatabase(prisma());
  await seedBuiltIns(prisma());
});

afterAll(async () => {
  await prisma().$disconnect();
});

describe("scraper review workflow", () => {
  it("ingests new postings, drafts on approval, keeps draft off Applications until second approval", async () => {
    const res = await ingestScrapedJobs({
      profile: "vivek",
      jobs: [
        {
          title: "Systems Engineer",
          company: "Navi",
          location: "Bengaluru",
          url: "https://in.linkedin.com/jobs/view/systems-engineer-at-navi-4435216110?position=1&pageNum=0",
          source: "linkedin",
          sourceName: "LinkedIn",
          externalId: "abc",
          postedAt: "2026-10-27",
          salary: "",
          description: longDescription,
          matchedQuery: "C++ Developer @ Bengaluru",
          experienceReason: "desc needs 1y",
        },
      ],
    });
    expect(res).toEqual({ received: 1, added: 1, skipped: 0, invalid: 0 });

    const [scraped] = await prisma().scrapedJob.findMany();
    const applicationId = await draftScrapedJob(scraped.id, context());
    expect(applicationId).toBeTruthy();

    // Hidden from Applications while awaitingReview is true
    expect(await loadApplicationRows({ sort: DEFAULT_SORT, archived: false })).toHaveLength(0);
    const viewBefore = await loadReviewView();
    expect(viewBefore.drafted).toHaveLength(1);

    await approveScrapedJob(scraped.id);
    expect(await loadApplicationRows({ sort: DEFAULT_SORT, archived: false })).toHaveLength(1);
  });

  it("resets interrupted DRAFTING postings back to PENDING on startup", async () => {
    await ingestScrapedJobs({
      profile: "vivek",
      jobs: [
        {
          title: "SDE 1",
          company: "Amazon",
          location: "Bengaluru",
          url: "https://www.amazon.jobs/en/jobs/123",
          source: "amazon",
          sourceName: "Amazon",
          externalId: "123",
          salary: "",
          description: longDescription,
          matchedQuery: "",
          experienceReason: "",
        },
      ],
    });
    const [scraped] = await prisma().scrapedJob.findMany();
    await prisma().scrapedJob.update({ where: { id: scraped.id }, data: { status: "DRAFTING" } });

    expect(await resetInterruptedScrapedDrafts()).toBe(1);
    const updated = await prisma().scrapedJob.findUniqueOrThrow({ where: { id: scraped.id } });
    expect(updated.status).toBe("PENDING");
    expect(updated.error).toMatch(/interrupted/i);
  });

  it("trims rejected postings while preventing them from coming back, and supports bulk rejection", async () => {
    await ingestScrapedJobs({
      profile: "vivek",
      jobs: [
        {
          title: "Backend Developer",
          company: "Example",
          location: "Hyderabad",
          url: "https://example.com/jobs/1",
          source: "linkedin",
          sourceName: "LinkedIn",
          externalId: "1",
          salary: "₹20L",
          description: longDescription,
          matchedQuery: "Backend",
          experienceReason: "junior title",
        },
        {
          title: "Embedded Engineer",
          company: "TI",
          location: "Bengaluru",
          url: "https://careers.ti.com/job/2",
          source: "ti",
          sourceName: "Texas Instruments",
          externalId: "2",
          salary: "",
          description: longDescription,
          matchedQuery: "Embedded",
          experienceReason: "junior title",
        },
      ],
    });
    const rows = await prisma().scrapedJob.findMany({ orderBy: { externalId: "asc" } });
    await rejectScrapedJob(rows[0].id);

    const rejected = await prisma().scrapedJob.findUniqueOrThrow({ where: { id: rows[0].id } });
    expect(rejected).toMatchObject({ status: "REJECTED", description: "", url: "", salary: "", location: "" });

    // Re-ingesting the rejected URL is skipped via dedupeKey
    const again = await ingestScrapedJobs({
      profile: "vivek",
      jobs: [
        {
          title: "Backend Developer",
          company: "Example",
          location: "Hyderabad",
          url: "https://example.com/jobs/1",
          source: "linkedin",
          sourceName: "LinkedIn",
          externalId: "1",
          salary: "",
          description: longDescription,
          matchedQuery: "",
          experienceReason: "",
        },
      ],
    });
    expect(again).toEqual({ received: 1, added: 0, skipped: 1, invalid: 0 });

    // Bulk reject skips already-rejected rows and rejects remaining
    expect(await rejectScrapedJobs(rows.map((r) => r.id))).toBe(1);
  });
});
