# Dossier + daily job scraper

One repo for the whole job hunt:

1. **The scraper** (`scraper/`, Python) searches LinkedIn, Indeed, Naukri, company
   career sites and remote boards every morning, filters to entry-level roles, and
   emails a digest.
2. **Dossier** (Next.js, repo root) is the application workspace: profile, base
   resume, applications, inbox, and the new **Review** queue.
3. **The human loop.** The scraper never applies to anything. It posts new
   postings to Dossier's Review queue. You approve a posting, Claude writes a
   resume and cover letter from your profile, you approve the draft, and only
   then does it become a Draft application. Dossier never sends an application
   by itself either; you send it.

```
scraper (cron / GitHub Actions)
   │  POST /api/scraper/jobs   Bearer SCRAPER_TOKEN
   ▼
Dossier Review queue  ── you approve a posting ──►  Claude draft
   ▲                                                   │
   └────────── you approve the draft ◄─────────────────┘
                          │
                          ▼
              Draft application (nothing sent)
```

## Quick start (local, no Docker)

Requirements: Node 20+ (24 recommended), Yarn 4 (`corepack enable`, or
`npm i -g @yarnpkg/cli-dist@4.18.1`), Python 3.11+, PostgreSQL 16+.

```bash
# 1. Environment
cp .env.example .env
yarn install
yarn hash-password          # paste the printed hash into DOSSIER_PASSWORD
openssl rand -base64 32     # DOSSIER_SECRET
openssl rand -hex 32        # SCRAPER_TOKEN
# fill DATABASE_URL and (for AI drafts) DOSSIER_AI_KEY in .env

# 2. Database
createdb dossier
yarn prisma migrate deploy
yarn prisma db seed

# 3. Dossier
yarn dev                    # http://localhost:3000
```

Sign in with the password you hashed. The first run opens an empty profile;
add your details under **Profile** and **Base resume** (or import a backup).

```bash
# 4. Scraper
cd scraper
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python run.py --profile vivek --dry-run   # no writes, no email
./venv/bin/python run.py --profile vivek             # push + digest email
```

`run.py --dry-run` still prints what would be sent to Dossier, but posts
nothing.

The scraper reads the same root `.env` for `DOSSIER_URL`, `SCRAPER_TOKEN` and
SMTP. A `scraper/.env`, if present, overrides it. Profiles live in
`scraper/profiles/`; `vivek.yaml` is the current one.

### The review loop

1. Open **Review** in Dossier's sidebar. The badge counts postings and drafts
   waiting for you.
2. **Approve & write draft** on a posting. Claude reads the posting and writes
   a resume and cover letter using only facts in your profile.
3. **Review draft** opens the application. Edit anything you like.
4. **Approve** on the draft card moves it into Applications as a Draft.
   **Reject** deletes the draft and prevents that posting from coming back.

A rejected posting stays rejected; the scraper's next run skips it. AI work
only starts on your click, and nothing is sent without you.

## Docker Compose

```bash
cp .env.example .env
docker compose build
docker/bin/yarn hash-password      # set DOSSIER_PASSWORD
docker compose up                  # Dossier on :3000
docker compose --profile scraper run --rm scraper   # one scrape
```

The `scraper` service is opt-in (`--profile scraper`), posts to the app over
the compose network, and mounts `scraper/data` so its seen-lists and digests
persist. See [DEPLOY.md](DEPLOY.md) for running it on a server and for the
GitHub Actions schedule.

## What the scraper searches

Configured in `scraper/profiles/vivek.yaml` (or `scraper/config.yaml` for the
legacy single-user run):

- **Boards:** LinkedIn, Indeed, Naukri, plus RemoteOK, Remotive, Wellfound and
  YC.
- **Company sites:** NVIDIA, Target, Intel, Adobe, Amazon, Microsoft, TI,
  Greenhouse, Lever, eBay, Qualcomm.
- **Filters:** last 24 hours, Bengaluru/Hyderabad (plus remote), title
  blocklist, a 0–2 year experience filter, and an AWS-certification override.
- **Email:** one digest per profile, sent only when SMTP is configured.

Job boards change their markup and anti-bot rules often; LinkedIn is the most
reliable source here. See `scraper/README.md` for per-source notes.

## Repository layout

| Path | What it is |
|------|------------|
| `src/`, `prisma/`, `public/` | Dossier (Next.js app, Prisma schema and migrations) |
| `src/app/(app)/review/` | The human review queue |
| `src/app/api/scraper/jobs/` | Token-authenticated ingest endpoint |
| `src/lib/scraper/` | Ingest, draft/approve/reject, review view |
| `scraper/` | Python scraper, profiles, sources, digest, Dockerfile |
| `scraper/jobscraper/dossier.py` | Pushes new postings into Review |
| `scraper/profiles/vivek.yaml` | Current search profile |
| `.ui/` | Legacy Frictionless job tracker (kept, no longer written by default) |
| `.github/workflows/daily-scrape.yml` | Daily scrape + digest |
| `compose.yml` | Postgres, Dossier, scraper, optional Ollama/Studio |

## Commands

```bash
yarn dev            # Next.js dev server
yarn build          # production build
yarn typecheck      # next typegen + tsc
yarn test           # unit + database tests (needs DATABASE_URL)
yarn lint
yarn prisma migrate deploy
yarn prisma db seed
yarn hash-password

cd scraper && ./venv/bin/python run.py --help
```

## Configuration notes

- **AI provider.** `DOSSIER_AI_PROVIDER=anthropic`, `DOSSIER_AI_MODEL=claude-sonnet-5`,
  and `DOSSIER_AI_KEY` in `.env`. The key can also be saved in Settings → AI
  provider, where it overrides the environment. The scraped-draft flow needs an
  Anthropic (or other configured) key; without one, approving a posting shows
  the provider's error on the card and nothing is written.
- **Scraper token.** `SCRAPER_TOKEN` must be at least 32 characters and match
  in both `.env` (Dossier) and the environment of the scraper process. The
  endpoint returns 503 when it is unset and 401 when it is wrong.
- **GitHub Actions.** Add repository secrets `DOSSIER_URL` (the publicly
  reachable Dossier URL) and `SCRAPER_TOKEN`. Without them the scrape still
  runs and emails; it just doesn't fill Review. The existing SMTP secrets are
  reused. `DOSSIER_AI_KEY` belongs to the server that runs Dossier, not the
  scraper's cron job.
- **Legacy tracker.** `scraper/profiles/vivek.yaml` sets
  `write_to_tracker: false`; the old Frictionless `.ui` dashboard is left
  untouched. Flip it to `true` if you still want both feeds.

## Credits and licence

Dossier is by [AienTech](https://github.com/AienTech/dossier) and is licensed
under AGPL-3.0; that licence covers this merged repository. The scraper code
came from `vivektangudu123/job-scraper`.
