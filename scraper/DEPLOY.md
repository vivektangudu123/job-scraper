# Deploying the scraper

> The merged repo's deployment guide is [../DEPLOY.md](../DEPLOY.md). This page
> documents the scraper-only image and its original GitHub Actions schedule;
> the workflow and Docker context have moved to the repo root. to run daily, remotely (GitHub Actions + Docker)

This runs the scraper **once a day on GitHub's servers** inside a Docker container
and **emails you the digest**. No machine of yours needs to be on. It's free for
this workload (public or private repo).

> **Mode: email-only.** The remote run does *not* touch your local `/ui` Job
> Tracker dashboard (that lives on your Mac). You review new jobs from the daily
> email. `WRITE_TO_TRACKER=false` is baked into the image for this reason.

## How it works

| Piece | Role |
|-------|------|
| `Dockerfile` | Builds the scraper into a container image. |
| `.github/workflows/daily-scrape.yml` | Runs the container daily at **03:00 UTC = 08:30 IST**. |
| `data/seen_jobs.json` | The "new jobs only" memory. The workflow **commits it back** to the repo after each run, so tomorrow only shows genuinely new postings. |
| GitHub **Secrets** | Your SMTP credentials, injected at runtime (never stored in the repo). |

The digest HTML is also uploaded as a workflow **artifact** (14-day retention) for debugging.

## One-time setup

### 1. Put this project in a GitHub repo

Your existing `data/seen_jobs.json` (~2000 already-seen jobs) is now tracked on
purpose, so seeding it avoids a giant first email:

```bash
cd /Users/vivek/Desktop/projects/scrapper
git init
git add .
git commit -m "Job scraper: daily GitHub Actions deploy"
gh repo create job-scraper --private --source=. --push
# (or create a repo in the GitHub UI and `git remote add origin ... && git push -u origin main`)
```

`.env`, `venv/`, and the rest of `data/` stay ignored — only `seen_jobs.json` is committed.

### 2. Add your email credentials as repository Secrets

In the repo: **Settings → Secrets and variables → Actions → New repository secret.**
Add each of these (values come from your local `.env`):

| Secret | Example |
|--------|---------|
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USER` | `your.gmail@gmail.com` |
| `SMTP_PASS` | your 16-char Gmail **App Password** (spaces removed) |
| `EMAIL_FROM` | `your.gmail@gmail.com` |
| `EMAIL_TO` | `rajni.sethi@optimizedelectrotech.com` |

> Gmail App Password: enable 2-Step Verification, then
> https://myaccount.google.com/apppasswords. If email isn't configured the run
> still succeeds — it just skips sending and keeps the digest as an artifact.

### 3. Test it now

**Actions** tab → **Daily job scrape** → **Run workflow** (the `workflow_dispatch`
button). Watch the logs; you should get an email within ~20 minutes (the run is
slow because of polite request delays + LinkedIn detail fetches).

After that it runs itself every day at 08:30 IST.

## Changing things

- **Time of day:** edit the `cron:` line in `.github/workflows/daily-scrape.yml`
  (it's UTC — subtract 5h30m from your IST target).
- **Keywords / cities / sources / filters:** edit `config.yaml` and push. No image
  rebuild needed on your side — the workflow rebuilds each run.
- **Stop the daily run:** disable the workflow in the Actions tab (or delete the
  cron line and keep only `workflow_dispatch` for manual runs).

## Run the container locally (same image the cloud uses)

```bash
docker build -t jobscraper:latest .
docker run --rm \
  -e SMTP_HOST -e SMTP_PORT -e SMTP_USER -e SMTP_PASS -e EMAIL_FROM -e EMAIL_TO \
  -v "$PWD/data:/app/data" \
  jobscraper:latest
```

## Notes / caveats

- **Microsoft careers** sometimes fails with an SSL hostname-mismatch from cloud
  IPs; the run degrades gracefully and everything else continues (many Microsoft
  roles still arrive via LinkedIn).
- The seen-list commit is tagged `[skip ci]` so it doesn't trigger another run.
- Because state is committed back, the repo gets one small commit per day. That's
  the standard pattern for a stateful scheduled scraper.
