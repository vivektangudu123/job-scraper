# Job Scraper — Project Status & Handoff

_Last updated: 2026-06-23_

A daily job scraper for **Bean** (sends to `beann6792@gmail.com`) that finds **entry-level
software/embedded jobs in Bengaluru + Hyderabad**, files them into a local **Frictionless
Job Tracker**, and **emails a digest**. Runs automatically every morning at **08:30**.

This file is the single source of truth for picking the project back up. Read it first.

---

## 1. What this project is (two parts)

1. **Frictionless Job Tracker** — a local web app (MCP server for Claude Code) that tracks
   job applications through a pipeline. Open it with `/ui` in Claude Code → **Job Tracker**.
   Data lives in `.ui/storage/job-tracker/data/data.json`.
2. **Custom Python scraper** (`jobscraper/` + `run.py`) — discovers NEW jobs daily, filters
   them, **writes them into the tracker** as `bookmarked` entries, and emails a digest.

The scraper *feeds* the tracker. They are separate but co-located in this folder.

---

## 2. Current state (as of last run)

- **Tracker holds 131 jobs**, by source: LinkedIn 87, **Amazon 39**, Target 3, NVIDIA 1, Adobe 1.
- **Email: ACTIVE** — sends from & to `beann6792@gmail.com` (Gmail App Password is in `.env`).
- **Daily schedule: INSTALLED & WORKING** — launchd `com.optimized.jobscraper`, runs 08:30 daily.
  **Project now lives at `~/jobscraper` (moved off `~/Desktop` on 2026-06-23 — see §7).**
- **Filter: strict entry-level** (≤2 yrs / SDE-1 / Junior / Associate) **OR AWS-certification** roles.

---

## 3. Search criteria (all in `config.yaml`)

- **Keywords:** SDE-1, Software Engineer, Associate Software Engineer, Python Developer,
  Backend Developer, C++ Developer, AWS Engineer, Embedded Software Engineer.
- **Cities:** Bengaluru + Hyderabad. **Window:** last 24h.
- **Experience filter (`experience_filter`):** keep only entry-level. Title rules drop
  Senior/Lead/Staff/Principal/Manager/SDE-2/3/II/III + numeric levels (Engineer 2/3/4, SDE 4);
  keep SDE-1/Junior/Associate/Graduate/New-grad/Engineer I. Ambiguous titles → fetch the job's
  detail page and check **years-of-experience** + **seniority** in the description.
- **AWS-cert override (`aws_cert_filter`):** keep ANY job whose title/description requires an
  AWS certification, regardless of level. Senior titles are only fetched if they have a
  cloud/AWS title hint (perf optimization to avoid wasted fetches).
- **`keep_ambiguous: false`** = strict (drop when level can't be confirmed).
- **Agency-repost de-dup:** collapses the same (company, title) reposted across many locations.

---

## 4. Sources & their reliability

| Source | Type | Status |
|---|---|---|
| **LinkedIn** | guest jobs API | ✅ reliable backbone (~30/query) |
| Indeed | scrape | ⚠️ Cloudflare-blocked, usually 0 |
| Naukri | JSON API | ⚠️ HTTP 406, usually 0 |
| **NVIDIA** | Workday CXS | ✅ works (mostly senior roles though) |
| **Target** | Workday CXS | ✅ works (mostly senior) |
| **Intel** | Workday CXS | ✅ works (mostly senior) |
| **Adobe** | Workday CXS | ✅ works |
| **Amazon** | amazon.jobs API | ✅ works well (lots of entry SDE roles) |
| **Texas Instruments** | Oracle Recruiting Cloud | ✅ works — ~126 India (Bengaluru) jobs; strong entry-level analog/embedded/SWE |
| **Greenhouse** (multi-company) | public board API | ✅ works — fans out over 11 curated companies (Databricks, GitLab, Twilio, Postman, Stripe, MongoDB, Rubrik, Samsara, Coinbase, Airbnb, Cloudflare); mostly senior, few entry-level |
| **Microsoft** | gcsservices API | ✅ works on the real machine; FAILS in sandboxed/proxied nets (TLS) |
| eBay | Phenom | ❌ `/api/jobs` 500 — public API locked |
| Qualcomm | Eightfold | ❌ 403 "Not authorized" — public API locked (but appears via LinkedIn) |

**Reality check:** NVIDIA/Target/Intel/Adobe post mostly *senior* roles in India, so the strict
entry-level filter drops most of them. **Amazon** and **TI** (Bengaluru) are the standouts for
entry-level volume.

**Not yet added (need custom/headless work):** Visa (Workday tenant rejects all calls), Arm
(iCIMS), Apple (custom), Cisco (Phenom), Samsung (fragmented Workday), Google (public API
retired). Many still surface via LinkedIn. Adding a Workday company = add an entry to the
`WORKDAY` dict in `jobscraper/sources/companies.py` (host/tenant/site) + a toggle in `config.yaml`.

**Adding more sources (added 2026-06-23):**
- **Greenhouse companies** — append `{"token": ..., "name": ...}` to the `GREENHOUSE` list in
  `jobscraper/sources/companies.py`. `token` is the board slug (verify it works:
  `curl https://boards-api.greenhouse.io/v1/boards/<token>/jobs`). The
  `my.greenhouse.io/jobs` aggregator itself needs a logged-in job-seeker account, so we use each
  company's public board API instead. Jobs are filtered to the target cities + engineering titles.
- **Oracle Recruiting Cloud (ORC)** companies (like TI) — the vanity careers domain proxies to an
  `*.oraclecloud.com` pod; hit `/hcmRestApi/resources/latest/recruitingCEJobRequisitions` there
  with `finder=findReqs;siteNumber=<CX_n>,selectedLocationsFacet=<id>,keyword=...`. JD is on the
  separate `recruitingCEJobRequisitionDetails` resource (`finder=ById;Id="<id>",siteNumber=<CX_n>`).

---

## 5. File map

```
scrapper/
├── run.py                       # entry point (python run.py [--dry-run])
├── config.yaml                  # ALL tuning: keywords, cities, sources, filters
├── .env                         # email creds (Gmail app password) — gitignored
├── requirements.txt
├── run_daily.sh                 # wrapper used by the 08:30 schedule (logs to data/cron.log)
├── install_schedule.sh          # install/uninstall the macOS launchd schedule
├── com.optimized.jobscraper.plist  # launchd template (daily 08:30)
├── PROJECT_STATUS.md            # << this file
├── README.md                    # user-facing usage
├── jobscraper/
│   ├── runner.py                # orchestration: scrape → dedupe → filter → tracker → email
│   ├── config.py                # loads config.yaml + .env
│   ├── models.py                # Job dataclass
│   ├── experience.py            # the experience + AWS-cert filter logic
│   ├── tracker.py               # writes jobs into the Frictionless data.json
│   ├── digest.py                # builds the HTML email
│   ├── emailer.py               # SMTP send
│   └── sources/
│       ├── http.py              # shared session + get/get_json/get_json_post
│       ├── linkedin.py          # guest search + detail-page fetch (seniority/desc)
│       ├── indeed.py            # best-effort
│       ├── naukri.py            # best-effort
│       └── companies.py         # Workday (NVIDIA/Target/Intel/Adobe) + Amazon + MS + TI (Oracle ORC)
│                                #   + Greenhouse (multi-company boards) + eBay/Qualcomm
├── data/                        # generated: digest.html, seen_jobs.json, cron.log, *_run.log
├── venv/                        # python venv (deps installed)
└── .ui/                         # Frictionless framework + job-tracker app (the dashboard)
    └── storage/job-tracker/data/data.json   # the tracker's jobs (also has *.bak backups)
```

---

## 6. How to run / operate

```bash
cd /Users/vivek/jobscraper

# manual run (scrape → filter → add to tracker → email)
./venv/bin/python run.py

# preview only (no tracker/email writes)
./venv/bin/python run.py --dry-run

# the daily wrapper (same thing, logs to data/cron.log)
./run_daily.sh

# view jobs:  open Claude Code here → /ui → Job Tracker → Bookmarked
# view digest: open data/digest.html

# schedule control
./install_schedule.sh             # install daily 08:30
./install_schedule.sh uninstall   # remove
launchctl kickstart -k "gui/$(id -u)/com.optimized.jobscraper"   # force-run now
```

**"New jobs only"** is tracked in `data/seen_jobs.json` (by URL). Delete it to re-surface
everything. Runtime is ~7–10 min (the LinkedIn/Workday detail-page fetches dominate).

---

## 7. How the daily schedule works (macOS launchd)

The daily run is driven by **launchd** (macOS's native scheduler — the right tool here; cron is
deprecated on macOS). The chain is 3 repo files + 1 system file:

```
launchd (macOS)
   │  fires at 08:30 local time, every day
   ▼
~/Library/LaunchAgents/com.optimized.jobscraper.plist   ← the live schedule (system copy)
   │  runs the program it points at
   ▼
~/jobscraper/run_daily.sh                                ← wrapper: cd, mkdir data/, log, run
   │  calls
   ▼
~/jobscraper/venv/bin/python run.py                      ← the actual scraper
```

- **`com.optimized.jobscraper.plist`** — in the repo this is a *template*; the live copy lives in
  `~/Library/LaunchAgents/`. It declares *what* and *when*:
  - `StartCalendarInterval` → `Hour 8, Minute 30` = every day at 08:30 local time.
  - `ProgramArguments` → the absolute path to `run_daily.sh`.
  - `RunAtLoad = false` → do **not** run on load; wait for the next 08:30.
  - `StandardOutPath`/`StandardErrorPath` → `data/launchd.out.log` / `data/launchd.err.log`.
- **`run_daily.sh`** — thin wrapper so a scheduled run behaves like a manual one: `cd`s into the
  project, stamps a timestamp into `data/cron.log`, runs `python run.py`, appends all output there.
- **`run.py`** — the scraper (scrape → filter → tracker → email).

**Installing / updating the schedule** — never hand-edit the system copy; `install_schedule.sh`
does it: it substitutes the real project path into the template (`__PROJECT_DIR__` →
`/Users/vivek/jobscraper`), writes it to `~/Library/LaunchAgents/`, then `launchctl unload`s +
`load`s it. (This is exactly what was re-run after the move so the schedule points at `~/jobscraper`.)

**Checking it's healthy:**
```bash
launchctl list | grep jobscraper          # registered? trailing number = last exit code (0 = ok)
launchctl print "gui/$(id -u)/com.optimized.jobscraper" | grep -E "last exit code|Hour|Minute"
tail -40 data/cron.log                     # what the last run actually did
launchctl kickstart -k "gui/$(id -u)/com.optimized.jobscraper"   # force a run now (don't wait for 08:30)
```

### 7a. The TCC / protected-folder trap (PERMANENTLY FIXED — moved off Desktop)

macOS **TCC** protects `~/Desktop`/`~/Documents`/`~/Downloads` — background agents (launchd) are
denied access to files there. While the project lived under `~/Desktop`, the 08:30 job kept
failing with "Operation not permitted".

The old workaround was granting **Full Disk Access to `/bin/bash`** — but that proved fragile:
it broke again on **2026-06-23** when Homebrew upgraded Python (3.14.4 → 3.14.6). launchd's bash
had FDA, but the new `venv/bin/python` interpreter (different Cellar path) did not, so it couldn't
even read `venv/pyvenv.cfg` → exit 1. Every `brew upgrade python` would re-break the FDA fix.

**Permanent fix applied 2026-06-23:** moved the whole project from `~/Desktop/projects/scrapper`
to **`~/jobscraper`** (not TCC-protected), recreated the venv, and reinstalled the schedule.
No binary needs special permission anymore, and it survives Python upgrades.

All paths are location-independent (`config.py` derives `ROOT` from `__file__`; `run_daily.sh`
uses `$(dirname …)`; the plist is regenerated by `install_schedule.sh`). The only move-time
chore is recreating `venv/` (its absolute paths bake in) — `python3.14 -m venv venv && pip
install -r requirements.txt`.

### 7b. Other timing gotchas

- **The Mac must be awake at 08:30.** launchd's `StartCalendarInterval` does **not** wake a
  sleeping Mac. If it's asleep at 08:30, the job runs **once at the next wake** (so you usually
  still get it, just later). If the Mac is fully off, that day is skipped.
- **If you ever move the project again**, re-run `./install_schedule.sh` from the new location
  (regenerates the plist) and recreate the `venv/`.
- **Changing the run time:** edit `Hour`/`Minute` in `com.optimized.jobscraper.plist`, then
  re-run `./install_schedule.sh`.

---

## 8. Email setup (done)

`.env` (gitignored) holds Gmail SMTP: from/to `beann6792@gmail.com`, with a 16-char Gmail
**App Password** (not the normal password; needs 2-Step Verification on). `load_email_config()`
detects placeholder values and skips email (saving to `data/digest.html`) if not real.

---

## 9. Decisions the user made (don't re-ask)

- Roles: software/embedded (Python, backend, C++, AWS, embedded). Cities: Bengaluru + Hyderabad.
- Filter: **keep strict entry-level** even for big-tech company sources (accepts that NVIDIA/
  Target/Intel yield few results).
- AWS-cert roles: keep regardless of level.
- eBay/Qualcomm headless (Playwright) scraping: **skip for now**.
- Add big-tech companies: wanted Visa/Arm/Google/Amazon/Apple/Adobe/Cisco/Intel/Samsung — only
  Amazon/Adobe/Intel were reachable and added; the rest need custom/headless work.

---

## 10. Open / optional TODO (pick up here next)

- [ ] **Role-type filter** — Amazon's search returns some non-engineering roles (Business
  Analyst, Recruiter, Logistics, Account Manager). Optional: restrict to software/engineering
  titles only. (User was offered this; not yet decided.)
- [ ] **Title edge-cases** — "SDEII" (no space) and "Associate Vice President" (matched on
  "associate") slipped through the filter. Add `sdeii` to excludes; treat "associate vice
  president"/"associate director"/"avp" as senior.
- [ ] eBay + Qualcomm via Playwright (deferred by user).
- [ ] Visa/Arm/Apple/Cisco/Samsung/Google direct scraping (need iCIMS/custom/headless adapters).
- [ ] Optional: catch-up-on-wake for the schedule if the Mac is often asleep at 08:30.

---

## 11. Quick health check (run this when resuming)

```bash
cd /Users/vivek/jobscraper
launchctl list | grep jobscraper                         # schedule loaded? (exit code 0 = ok)
./venv/bin/python -c "from jobscraper.config import load_email_config; print('email', 'ACTIVE' if load_email_config() else 'pending')"
./venv/bin/python -c "import json; print(len(json.load(open('.ui/storage/job-tracker/data/data.json'))['applications']), 'jobs in tracker')"
tail -5 data/cron.log                                    # last scheduled run output
```
