"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState, useTransition, type ReactNode } from "react";

import { PageHeader } from "@/components/page-header";
import { toast, toastResult } from "@/components/toast";
import { Button, buttonClassName } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useJob } from "@/hooks/use-job";
import type { ReviewJobView, ReviewView } from "@/lib/scraper/view";

import { approveScrapedDraft, prepareScrapedDraft, rejectScrapedPosting, rejectScrapedPostings } from "./actions";

type DraftResult = { applicationId: string };

/**
 * Review (SCR-1): the daily scraper's postings, and the drafts Claude wrote
 * from the ones approved. The person is the loop: approve a posting before
 * any AI work, then approve the draft before it joins Applications. Nothing
 * is sent from here.
 */
export function ReviewScreen({ view }: { view: ReviewView }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [sourceFilter, setSourceFilter] = useState<string>("all");
  const [query, setQuery] = useState<string>("");
  const [confirmBulkReject, setConfirmBulkReject] = useState<boolean>(false);

  const hide = (id: string, gone: boolean) =>
    setHidden((current) => {
      const next = new Set(current);
      if (gone) next.add(id);
      else next.delete(id);
      return next;
    });

  const reject = (job: ReviewJobView) =>
    startTransition(async () => {
      hide(job.id, true);
      const result = await rejectScrapedPosting({ scrapedJobId: job.id });
      if (!result.ok) {
        hide(job.id, false);
        return toast(result.error);
      }
      toast("Rejected. The scraper won't bring this one back.");
      router.refresh();
    });

  const allNewJobs = useMemo(() => view.pending.filter((job) => !hidden.has(job.id)), [view.pending, hidden]);
  const drafts = useMemo(() => view.drafted.filter((job) => !hidden.has(job.id)), [view.drafted, hidden]);

  const sources = useMemo(() => {
    const counts = new Map<string, { key: string; label: string; count: number }>();
    for (const job of allNewJobs) {
      const key = job.source || "other";
      const label = job.sourceName || job.source || "Other";
      const entry = counts.get(key);
      if (entry) entry.count += 1;
      else counts.set(key, { key, label, count: 1 });
    }
    return [...counts.values()].sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
  }, [allNewJobs]);

  const activeSource = sourceFilter === "all" || sources.some((s) => s.key === sourceFilter) ? sourceFilter : "all";

  const filteredNewJobs = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return allNewJobs.filter((job) => {
      if (activeSource !== "all" && (job.source || "other") !== activeSource) return false;
      if (!needle) return true;
      const haystack = `${job.title} ${job.company} ${job.facts} ${job.matchedQuery} ${job.experienceReason}`.toLowerCase();
      return haystack.includes(needle);
    });
  }, [allNewJobs, activeSource, query]);

  const rejectShown = () => {
    const ids = filteredNewJobs.map((job) => job.id);
    if (ids.length === 0) return;
    setConfirmBulkReject(false);
    startTransition(async () => {
      setHidden((current) => {
        const next = new Set(current);
        for (const id of ids) next.add(id);
        return next;
      });
      const result = await rejectScrapedPostings({ scrapedJobIds: ids });
      if (!result.ok) {
        setHidden((current) => {
          const next = new Set(current);
          for (const id of ids) next.delete(id);
          return next;
        });
        return toast(result.error);
      }
      router.refresh();
    });
  };

  const empty = allNewJobs.length === 0 && drafts.length === 0;

  return (
    <>
      <PageHeader
        title="Review queue"
        description="The daily scraper drops new postings here. You approve one before Claude writes anything, then approve the draft before it joins Applications. Nothing is ever sent automatically."
      />
      <div className="flex flex-col gap-8 px-10 pb-20">
        <Card padding="none" className="px-7 py-2">
          <dl>
            <Fact label="Waiting for you">
              {view.counts.pending} {view.counts.pending === 1 ? "posting" : "postings"}
              {view.counts.drafted > 0 && ` · ${view.counts.drafted} ${view.counts.drafted === 1 ? "draft" : "drafts"}`}
            </Fact>
            <Fact label="Last posting">{view.lastFound ?? "Nothing yet"}</Fact>
            <Fact label="Scraper profile">{view.profile ?? "Not run yet"}</Fact>
          </dl>
        </Card>

        <section aria-labelledby="review-how" className="flex flex-col gap-2">
          <h2 id="review-how" className="font-serif text-section">
            How the loop works
          </h2>
          <ol className="grid gap-2 text-sm text-muted sm:grid-cols-4">
            <Step number="1" title="Scraper finds jobs" body="LinkedIn, company sites and remote boards, filtered to your level." />
            <Step number="2" title="You approve a posting" body="Nothing is written before this click." />
            <Step number="3" title="Claude drafts" body="A resume and cover letter from your profile, using only facts you added." />
            <Step number="4" title="You approve and send" body="Review the draft, then send it yourself. Dossier never sends." />
          </ol>
        </section>

        <Section
          title="New postings"
          count={
            filteredNewJobs.length !== allNewJobs.length
              ? `${filteredNewJobs.length} of ${allNewJobs.length} shown`
              : `${allNewJobs.length} waiting`
          }
        >
          {allNewJobs.length > 1 && (
            <div className="flex flex-col gap-2.5 rounded-card border border-line-card bg-card px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="search"
                  value={query}
                  onChange={(event) => {
                    setQuery(event.target.value);
                    setConfirmBulkReject(false);
                  }}
                  placeholder="Filter by title, company, location, or keyword…"
                  aria-label="Filter postings"
                  className="min-w-[220px] flex-1 rounded-md border border-line bg-paper px-3 py-1.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-accent"
                />
                {filteredNewJobs.length > 0 && (
                  confirmBulkReject ? (
                    <div className="flex items-center gap-1.5">
                      <Button variant="danger-text" size="sm" aria-disabled={pending || undefined} onClick={() => !pending && rejectShown()}>
                        Confirm reject ({filteredNewJobs.length})
                      </Button>
                      <Button variant="secondary" size="sm" onClick={() => setConfirmBulkReject(false)}>
                        Cancel
                      </Button>
                    </div>
                  ) : (
                    <Button variant="danger-text" size="sm" onClick={() => setConfirmBulkReject(true)}>
                      Reject shown ({filteredNewJobs.length})
                    </Button>
                  )
                )}
              </div>
              {sources.length > 1 && (
                <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by source">
                  <FilterPill
                    active={activeSource === "all"}
                    onClick={() => {
                      setSourceFilter("all");
                      setConfirmBulkReject(false);
                    }}
                  >
                    All ({allNewJobs.length})
                  </FilterPill>
                  {sources.map((source) => (
                    <FilterPill
                      key={source.key}
                      active={activeSource === source.key}
                      onClick={() => {
                        setSourceFilter(source.key);
                        setConfirmBulkReject(false);
                      }}
                    >
                      {source.label} ({source.count})
                    </FilterPill>
                  ))}
                </div>
              )}
            </div>
          )}

          {allNewJobs.length === 0 ? (
            <Empty>{empty ? "Nothing waiting. The scraper runs on its schedule and drops new postings here." : "No new postings waiting for a look."}</Empty>
          ) : filteredNewJobs.length === 0 ? (
            <Empty>No postings match your current filter.</Empty>
          ) : (
            <ul className="flex flex-col gap-3">
              {filteredNewJobs.map((job) => (
                <li key={job.id}>
                  <ScrapedCard job={job} onReject={() => reject(job)} />
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Drafts to review" count={`${drafts.length} waiting`}>
          {drafts.length === 0 ? (
            <Empty>No drafts yet. Approve a posting above and Claude writes it; it comes back here.</Empty>
          ) : (
            <ul className="flex flex-col gap-3">
              {drafts.map((job) => (
                <li key={job.id}>
                  <ScrapedCard job={job} onReject={() => reject(job)} draft />
                </li>
              ))}
            </ul>
          )}
        </Section>

        {view.counts.approved + view.counts.rejected > 0 && (
          <p className="text-meta text-muted">
            {view.counts.approved} approved and {view.counts.rejected} rejected so far. Rejected postings never come back.
          </p>
        )}
      </div>
      {/* `pending` keeps a second click from starting a second job while the first is in flight. */}
      <span className="sr-only" role="status">
        {pending ? "Working…" : ""}
      </span>
    </>
  );
}

function FilterPill({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={
        active
          ? "rounded-full bg-ink px-3 py-1 text-xs font-medium text-paper"
          : "rounded-full border border-line bg-paper px-3 py-1 text-xs text-muted hover:text-ink"
      }
    >
      {children}
    </button>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 border-t border-line py-3.5 text-sm first:border-t-0 sm:flex-row sm:justify-between sm:gap-4">
      <dt className="text-muted">{label}</dt>
      <dd className="sm:text-right">{children}</dd>
    </div>
  );
}

function Step({ number, title, body }: { number: string; title: string; body: string }) {
  return (
    <li className="rounded-card border border-line-card bg-card px-4 py-3">
      <p className="text-xs font-semibold text-muted">Step {number}</p>
      <p className="mt-0.5 text-sm font-medium text-ink">{title}</p>
      <p className="mt-1 text-meta text-muted">{body}</p>
    </li>
  );
}

function Section({ title, count, children }: { title: string; count: string; children: ReactNode }) {
  const id = `review-${title.toLowerCase().replace(/\W+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id={id} className="font-serif text-section">
          {title}
        </h2>
        <p className="text-meta text-muted">{count}</p>
      </div>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-card border border-line-card bg-card px-5 py-4 text-sm text-muted">{children}</p>;
}

function OpenPosting({ url }: { url: string }) {
  if (!url) return null;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className={buttonClassName("secondary", "sm")}>
      Open posting <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

/** A scraped posting: what it is, where it came from, and the actions for its stage. */
function ScrapedCard({ job, onReject, draft = false }: { job: ReviewJobView; onReject: () => void; draft?: boolean }) {
  const router = useRouter();
  const [jobId, setJobId] = useState(job.draftJobId);
  const [starting, startTransition] = useTransition();
  const [approving, startApproval] = useTransition();

  const running = useJob<DraftResult>(jobId, 0, (update) => {
    if (update.status === "DONE") {
      setJobId(null);
      toast("The draft is ready for your review.");
      router.refresh();
    } else if (update.status === "FAILED") {
      setJobId(null);
      toast(update.error ?? "The draft couldn't be prepared.");
      router.refresh();
    }
  });
  const preparing = starting || Boolean(jobId);

  const prepare = () =>
    startTransition(async () => {
      const result = toastResult(await prepareScrapedDraft({ scrapedJobId: job.id }));
      if (!result.ok) return;
      if (result.data.applicationId) router.refresh();
      else setJobId(result.data.jobId);
    });

  const approve = () =>
    startApproval(async () => {
      if (toastResult(await approveScrapedDraft({ scrapedJobId: job.id })).ok) router.refresh();
    });

  return (
    <Card padding="none" className="flex flex-col gap-3.5 px-6 py-5">
      <div className="flex flex-col gap-0.5">
        <h3 className="font-serif text-[20px] leading-tight text-pretty">{job.title}</h3>
        {job.company && <p className="text-sm text-ink">{job.company}</p>}
        {job.facts && <p className="text-meta text-muted">{job.facts}</p>}
        <p className="text-xs text-muted">{job.origin}</p>
        {job.matchedQuery && <p className="text-xs text-muted">Search: {job.matchedQuery}</p>}
      </div>

      {job.experienceReason && <p className="text-meta text-muted">Level filter: {job.experienceReason}</p>}

      {job.description.trim() && (
        <details className="rounded-card border border-line-card bg-paper px-3.5 py-2.5 text-meta text-muted">
          <summary className="cursor-pointer text-ink">Posting preview</summary>
          <p className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap">{job.description.slice(0, 4000)}</p>
        </details>
      )}

      {job.error && (
        <p role="alert" className="text-meta text-error">
          {job.error}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2.5 border-t border-line pt-3.5">
        {draft ? (
          <>
            {job.applicationId && (
              <Link href={`/applications/${job.applicationId}`} className={buttonClassName("primary", "sm", "hover:text-on-primary")}>
                Review draft
              </Link>
            )}
            <Button
              variant="secondary"
              size="sm"
              aria-disabled={approving || undefined}
              onClick={() => !approving && approve()}
            >
              {approving ? "Approving…" : "Approve"}
            </Button>
          </>
        ) : (
          <Button size="sm" aria-disabled={preparing || undefined} onClick={() => !preparing && prepare()}>
            {preparing ? "Writing draft…" : "Approve & write draft"}
          </Button>
        )}
        <OpenPosting url={job.url} />
        {preparing && running?.step && (
          <span role="status" className="text-meta text-muted">
            {running.step}
          </span>
        )}
        <Button variant="danger-text" size="sm" className="ml-auto" onClick={onReject}>
          Reject
        </Button>
      </div>
    </Card>
  );
}
