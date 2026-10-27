import type { Metadata } from "next";

import { loadReviewView } from "@/lib/scraper/view";

import { ReviewScreen } from "./review-screen";

export const metadata: Metadata = { title: "Review queue" };

/** The daily scraper's inbox (SCR-1): a person approves each posting and each draft. */
export default async function ReviewPage() {
  return <ReviewScreen view={await loadReviewView()} />;
}
