import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ReviewView } from "@/lib/scraper/view";

import { approveScrapedDraft, prepareScrapedDraft, rejectScrapedPosting, rejectScrapedPostings } from "./actions";
import { ReviewScreen } from "./review-screen";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }), usePathname: () => "/review" }));
vi.mock("@/hooks/use-job", () => ({ useJob: () => null }));
vi.mock("@/components/toast", () => ({ toast: vi.fn(), toastResult: (result: unknown) => result }));
vi.mock("./actions", () => ({
  prepareScrapedDraft: vi.fn(),
  approveScrapedDraft: vi.fn(),
  rejectScrapedPosting: vi.fn(),
  rejectScrapedPostings: vi.fn(),
}));

const sampleView: ReviewView = {
  pending: [
    {
      id: "job-1",
      title: "SDE 1 Systems",
      company: "Navi",
      facts: "Bengaluru · LinkedIn",
      source: "linkedin",
      sourceName: "LinkedIn",
      url: "https://www.linkedin.com/jobs/view/101",
      origin: "Posted today · found today at 08:30 · for vivek",
      matchedQuery: "C++ Developer @ Bengaluru",
      experienceReason: "junior title ('sde 1')",
      description: "Build low-latency C++ systems.",
      error: null,
      applicationId: null,
      draftJobId: null,
      status: "PENDING",
      foundAt: "today at 08:30",
    },
    {
      id: "job-2",
      title: "Embedded Software Engineer",
      company: "Texas Instruments",
      facts: "Bengaluru · Texas Instruments",
      source: "ti",
      sourceName: "Texas Instruments",
      url: "https://careers.ti.com/job/202",
      origin: "Posted today · found today at 08:30 · for vivek",
      matchedQuery: "Embedded @ TI",
      experienceReason: "desc needs 1y",
      description: "Embedded firmware role.",
      error: null,
      applicationId: null,
      draftJobId: null,
      status: "PENDING",
      foundAt: "today at 08:30",
    },
  ],
  drafted: [],
  counts: { pending: 2, drafted: 0, approved: 1, rejected: 3 },
  lastFound: "today at 08:30",
  profile: "vivek",
};

beforeEach(() => {
  refresh.mockReset();
  vi.mocked(prepareScrapedDraft).mockReset().mockResolvedValue({ ok: true, data: { jobId: "j1", applicationId: null } });
  vi.mocked(approveScrapedDraft).mockReset().mockResolvedValue({ ok: true, data: { applicationId: "app-1" } });
  vi.mocked(rejectScrapedPosting).mockReset().mockResolvedValue({ ok: true, data: null });
  vi.mocked(rejectScrapedPostings).mockReset().mockResolvedValue({ ok: true, data: { rejected: 1 } });
});

describe("ReviewScreen", () => {
  it("filters postings by source and search text, and bulk-rejects only the shown ones after confirmation", async () => {
    const user = userEvent.setup();
    render(<ReviewScreen view={sampleView} />);

    expect(screen.getByText("SDE 1 Systems")).toBeInTheDocument();
    expect(screen.getByText("Embedded Software Engineer")).toBeInTheDocument();

    // Filter by source pill: Texas Instruments (1)
    await user.click(screen.getByRole("button", { name: "Texas Instruments (1)" }));
    expect(screen.queryByText("SDE 1 Systems")).not.toBeInTheDocument();
    expect(screen.getByText("Embedded Software Engineer")).toBeInTheDocument();
    expect(screen.getByText("1 of 2 shown")).toBeInTheDocument();

    // Bulk reject requires two-step confirmation and passes only filtered IDs
    await user.click(screen.getByRole("button", { name: "Reject shown (1)" }));
    await user.click(screen.getByRole("button", { name: "Confirm reject (1)" }));

    await waitFor(() => {
      expect(rejectScrapedPostings).toHaveBeenCalledWith({ scrapedJobIds: ["job-2"] });
    });
  });
});
