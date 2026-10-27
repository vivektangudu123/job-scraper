# Daily Job Scraper + Frictionless Job Tracker

> This is the scraper half of the merged repository. The primary app is Dossier
> at the repo root; see the [root README](../README.md) and
> [DEPLOY.md](../DEPLOY.md). New postings now go to Dossier's Review queue by
> default (`write_to_tracker: false` in `profiles/vivek.yaml`).

A two-part setup for your daily job hunt:

1. **Daily scraper** (this Python project) — searches job boards every morning for
   **new** postings matching your keywords/cities, adds them to your tracker, and
   emails you a digest.
2. **Frictionless Job Tracker** (already installed) — a local web dashboard, opened
   with `/ui` in Claude Code, where you manage applications through the pipeline
   (bookmarked → applied → interview → offer). Paste any job URL and Claude fills in
   the company, salary, and HQ details.

The scraper **feeds** the tracker: every job it finds shows up in the dashboard as
a **bookmarked** entry, ready for you to review and apply.

---

## What it searches (current config)

- **Keywords:** Software Engineer, Python Developer, Backend Developer, C++ Developer,
  AWS Engineer, Embedded Software Engineer
- **Cities:** Bengaluru, Hyderabad
- **Window:** jobs posted in the last 24 hours
- **Sources:**
  - **LinkedIn** — public guest endpoint, the reliable backbone.
  - **Indeed** & **Naukri** — best-effort. These sites aggressively block bots, so
    some days they return nothing. The scraper degrades gracefully and LinkedIn
    keeps working.
- **Company career sites** (configured under `companies:` in `config.yaml`):
  - **NVIDIA** (Workday) — ✅ reliable.
  - **Target** (Workday) — ✅ reliable.
  - **Microsoft** (gcsservices careers API) — ✅ works from your machine. (In some
    sandboxed/proxied networks the TLS handshake fails; a normal home/office network
    is fine.)
  - **eBay** (Phenom) & **Qualcomm** (Eightfold) — ⚠️ best-effort. Their public APIs
    are currently locked (HTTP 500 / 403) and usually return nothing. To scrape these
    reliably you'd need a headless browser (Playwright) — ask Claude to add it. Note
    that many eBay/Qualcomm roles still get picked up via the LinkedIn source.

  Company jobs run through the **same** experience + AWS-cert filter as the boards.
  Add another Workday company by adding an entry to `WORKDAY` in
  `jobscraper/sources/companies.py` (host, tenant, site).

Change any of this by editing **`config.yaml`** — no code changes needed.

### Experience / level filter

Only **entry-level** roles are kept: **SDE-1 / Junior / Associate / 1–2 years**.
A job is kept if **either**:
- it is entry-level (1–2 years), **or**
- it requires an **AWS certification** (any level).

How it decides (in `jobscraper/experience.py`, tuned via `config.yaml`):
1. **Title rules** (no network): drop Senior/Lead/Staff/Principal/Manager/SDE-2/3/II/III;
   keep SDE-1/Junior/Associate/Graduate; keep anything with "AWS Certified" in the title.
2. **Detail check** for ambiguous titles (e.g. plain "Software Engineer"): the scraper
   fetches the LinkedIn job page and reads its **Seniority level** and the
   **years-of-experience** stated in the description, plus scans for **AWS certification**
   keywords. (LinkedIn often reports seniority as "Not Applicable", so years-in-description
   is the main signal.)

Tunables under `experience_filter` and `aws_cert_filter` in `config.yaml`:
- `max_years` — the experience ceiling (default 2).
- `keep_ambiguous` — if level still can't be confirmed, keep (`true`) or drop (`false`,
  default = strict). Set `true` if you feel too many roles are being dropped.
- `aws_cert_filter.keywords` — the certification phrases that trigger the keep-override.

---

## One-time setup

Already done for you:
- Python virtual environment in `venv/` with dependencies installed.
- Frictionless + Job Tracker app installed (MCP server registered with Claude Code).

**To enable email** (optional but recommended):
```bash
cp .env.example .env
# then edit .env — easiest is a Gmail App Password (instructions inside the file)
```
Without `.env`, the scraper still runs and writes new jobs to the tracker; it just
saves the digest to `data/digest.html` instead of emailing it.

---

## Running it

```bash
# Full run: scrape → add new jobs to tracker → email digest
./venv/bin/python run.py

# Preview only: scrape + build digest, no tracker/email writes
./venv/bin/python run.py --dry-run
```

Open the digest after a run: `open data/digest.html`

### View your jobs in the dashboard
In Claude Code, run `/ui`, then pick **Job Tracker** from the app menu. New scraped
jobs appear in the **Bookmarked** filter.

---

## Run it automatically every day

The daily run is scheduled in the cloud via GitHub Actions (Docker). See
[`DEPLOY.md`](DEPLOY.md) for setup and how to change the schedule.

---

## How "new jobs only" works

`data/seen_jobs.json` records every job the scraper has ever seen (by URL). Each run
only reports jobs not in that list, so your daily email is genuinely just the new
postings. Delete that file to start fresh.

---

## Files

| Path | What it is |
|------|------------|
| `config.yaml` | Your keywords, cities, sources, filters — **edit this** |
| `.env` | Email credentials (you create from `.env.example`) |
| `run.py` | Entry point |
| `jobscraper/` | The scraper package (sources, tracker writer, emailer, digest) |
| `Dockerfile` | Container image for the scheduled cloud run |
| `.github/workflows/daily-scrape.yml` | Daily GitHub Actions schedule |
| `data/` | Generated: digest, seen-list, logs |
| `.ui/` | Frictionless framework + Job Tracker app |

---

## A note on scraping reliability

Job boards change their markup and anti-bot defenses often. If a source stops
returning results:
- **LinkedIn** is the one to rely on; it's the most stable here.
- For **Indeed/Naukri**, the selectors in `jobscraper/sources/indeed.py` and
  `naukri.py` may need a refresh — ask Claude to update them.
- Be polite: `request_delay_seconds` in `config.yaml` throttles requests. Lowering
  it too far risks getting your IP rate-limited.
