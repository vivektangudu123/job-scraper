# Deploying Dossier + the scraper

Two processes, one repository:

- **Dossier** (Next.js + PostgreSQL): the review queue, profile, drafts.
- **The scraper** (Python): runs on a schedule, posts new postings to Dossier,
  emails the digest. It can run as a GitHub Action, a cron job, or a container.

The human loop means neither process needs an employer-facing credential.
There is nothing to "auto-apply" and no mail is sent to employers by either.

## 1. Run Dossier on a server

The production image reads all configuration from the environment at start.

```bash
git clone <this repo> && cd scrapper
cp .env.example .env
# edit .env: DOSSIER_PASSWORD, DOSSIER_SECRET, DATABASE_URL, DOSSIER_AI_KEY,
# SCRAPER_TOKEN, DOSSIER_PUBLIC_URL

docker build --target production -t dossier .
docker run -d --name dossier --restart unless-stopped \
  -p 127.0.0.1:3000:3000 \
  --env-file .env \
  -v dossier-data:/data \
  dossier
```

`docker/start.sh` runs `prisma migrate deploy`, the idempotent seed, then the
server. Put a TLS reverse proxy (Caddy, nginx, Traefik) in front of
`127.0.0.1:3000`; set `DOSSIER_PUBLIC_URL=https://your.host` so Google's OAuth
redirect and the scraper link use the right address.

Use a managed PostgreSQL (Neon, Supabase, RDS) or a Postgres container on the
same host. `DATABASE_URL` must be a `postgresql://` URL reachable from the
container. Keep `DOSSIER_DATA_DIR=/data` and mount it: backups and exports are
written there.

The server needs `DOSSIER_AI_KEY` for the Claude draft step. It is read from
the environment on first use, or saved encrypted from **Settings → AI provider**.
`DOSSIER_AI_PROVIDER=anthropic` and `DOSSIER_AI_MODEL=claude-sonnet-5` are the
defaults in `.env.example`.

### Compose alternative

`compose.yml` is the development stack (hot reload, Postgres, optional Ollama
and Prisma Studio). For a personal server it also works:

```bash
docker compose up -d --build db app
```

Do not expose the dev image to the internet without TLS and a proxy. Build the
production target for anything beyond a trusted LAN.

## 2. Point the scraper at it

On the server or in GitHub Actions, the scraper needs:

| Variable | Value |
|----------|-------|
| `DOSSIER_URL` | `https://your.host` (no trailing slash) |
| `SCRAPER_TOKEN` | the same 32+ character token as Dossier's `.env` |
| `SMTP_*`, `EMAIL_FROM`, `EMAIL_TO` | digest email (optional) |

A token can be generated with `openssl rand -hex 32`.

### GitHub Actions (daily)

`.github/workflows/daily-scrape.yml` builds `scraper/` and runs every profile at
03:00 UTC. Set the repository secrets once:

```bash
gh secret set DOSSIER_URL --body "https://your.host"
gh secret set SCRAPER_TOKEN --body "$(openssl rand -hex 32)"   # then set the same value on the server
gh secret list
```

The existing `SMTP_*` and `EMAIL_*` secrets are reused. If `DOSSIER_URL` or
`SCRAPER_TOKEN` is missing, the scrape still runs and emails; it just skips the
Review queue. The workflow commits updated seen-lists back to the repo, so the
next run only reports genuinely new postings.

GitHub's runners cannot reach `localhost`. If Dossier runs on your laptop,
either use the local schedule below or expose it through a tunnel; a tunnel
that is down simply means the push is skipped, never an auto-apply.

`DOSSIER_AI_KEY` is a secret of the Dossier server, not of the scraper job. If
you deploy Dossier through a platform that reads GitHub secrets, add it there
as `DOSSIER_AI_KEY`; otherwise put it in the server's `.env`.

### Local schedule (macOS)

```bash
cd scraper
./install_schedule.sh          # daily at 08:30, runs run.py --all
./run_daily.sh                 # run once now
./install_schedule.sh uninstall
```

Logs: `scraper/data/cron.log`. The schedule uses `scraper/venv`, the root
`.env`, and posts to `http://localhost:3000` from `DOSSIER_URL`.

### One-off container

```bash
docker build -t jobscraper ./scraper
docker run --rm \
  -e DOSSIER_URL=https://your.host \
  -e SCRAPER_TOKEN=... \
  -e SMTP_HOST -e SMTP_PORT -e SMTP_USER -e SMTP_PASS -e EMAIL_FROM \
  -v "$PWD/scraper/data:/app/data" \
  jobscraper
```

## 3. Verify a deployment

```bash
curl https://your.host/api/health
# 200 means the app and database are up.

curl -X POST https://your.host/api/scraper/jobs \
  -H "Authorization: Bearer $SCRAPER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"profile":"smoke","jobs":[{"title":"Test","company":"Test","url":"https://example.com/job/1"}]}'
# {"received":1,"added":1,...} then the posting appears on Review.
```

Reject the test posting afterwards; rejected postings do not come back.

## Security checklist

- `DOSSIER_PASSWORD` is an argon2id hash, never the password. Change it with
  `yarn hash-password` (or the production image's `hash-password` command).
- `DOSSIER_SECRET` is at least 32 random characters and backed up: it decrypts
  saved API keys. Rotating it signs everyone out and requires re-entering keys.
- `SCRAPER_TOKEN` is long and unique; rotate it in both places at once.
- Serve over HTTPS. Keep the database port closed to the internet.
- Dossier has one user and no account system: anyone with the password can read
  every application. Keep backups of `DOSSIER_DATA_DIR`.
