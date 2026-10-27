# Working in this repo

Merged Dossier + Python job scraper. Dossier is the app at the repo root; the
scraper lives in `scraper/`.

## Commands

```bash
yarn dev             # Dossier on :3000
yarn typecheck
yarn test            # needs DATABASE_URL; load .env first: set -a; . ./.env; set +a
yarn lint
yarn prisma migrate deploy
yarn prisma generate
yarn hash-password

cd scraper && ./venv/bin/python run.py --profile vivek --dry-run
```

## Architecture

- `src/app/(app)/review/` is the human loop UI.
- `POST /api/scraper/jobs` (`src/app/api/scraper/jobs/route.ts`) is the only
  scraper entry point. It authenticates with `SCRAPER_TOKEN` and calls
  `ingestScrapedJobs`; it must never start AI work or create an application.
- `src/lib/scraper/draft.ts` is the approval path: a person approves a posting
  (PENDING → DRAFTING), the AI writes documents, then a second approval
  (DRAFTED → APPROVED) creates a Draft application. Nothing is sent.
- `scraper/jobscraper/dossier.py` posts new postings; failures are non-fatal.
- `prisma/schema.prisma`: `ScrapedJob`, `ScrapedJobStatus`, and
  `ApplicationOrigin.SCRAPER` belong to this integration.

Keep the human loop intact: no automatic application, draft approval, or send.
Use the existing background job runner (`src/lib/jobs`) rather than new workers,
and the existing document read/write jobs rather than new AI calls.

## Legacy

`.ui/` is the old Frictionless job tracker. Leave it working; the scraper no
longer writes to it by default (`write_to_tracker: false` in the profile).

<!-- BEGIN:nextjs-agent-rules -->

# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->
