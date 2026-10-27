import { timingSafeEqual } from "node:crypto";

import { env } from "@/lib/env";
import { logServerError } from "@/lib/log";
import { scrapePayloadSchema, ingestScrapedJobs } from "@/lib/scraper/ingest";

// The daily scraper's door (SCR-1): the Python scraper posts what it found
// here, with the bearer token from SCRAPER_TOKEN. It only fills the Review
// queue; it never starts AI work, creates an application or sends anything.
// This route isn't wrapped in route(), which needs a browser session: the
// token is its credential. The proxy lets it through for the same reason.

export const dynamic = "force-dynamic";

function authorized(request: Request): boolean {
  const expected = env.SCRAPER_TOKEN;
  if (!expected) return false;
  const header = request.headers.get("authorization") ?? "";
  const received = /^Bearer\s+(.+)$/i.exec(header)?.[1] ?? "";
  const a = Buffer.from(received);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

export async function POST(request: Request): Promise<Response> {
  if (!env.SCRAPER_TOKEN) {
    return Response.json({ error: "The scraper endpoint is off: set SCRAPER_TOKEN first." }, { status: 503 });
  }
  if (!authorized(request)) {
    return Response.json({ error: "Invalid scraper token." }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json({ error: "Send a JSON body." }, { status: 400 });
  }
  const parsed = scrapePayloadSchema.safeParse(body);
  if (!parsed.success) {
    return Response.json({ error: "Invalid payload.", issues: parsed.error.issues.map((issue) => issue.message) }, { status: 400 });
  }

  try {
    const result = await ingestScrapedJobs(parsed.data);
    return Response.json(result, { headers: { "cache-control": "no-store" } });
  } catch (error) {
    logServerError("POST /api/scraper/jobs", error);
    return Response.json({ error: "The postings couldn't be saved." }, { status: 500 });
  }
}
