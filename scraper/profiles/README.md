# Profiles — one search config per resume/person

Each `*.yaml` file here is a **complete, standalone** job-search config for one
person, tuned to their resume. Up to **10** profiles are supported.

Two fields are required on top of the normal `config.yaml` keys:

```yaml
name: "Full Name"                     # shown in the digest + email subject
email_to: "person@company.com"        # where THIS person's digest is sent
```

Everything else (keywords, locations, sources, filters, companies, boards) is
the same schema as the root `config.yaml` — copy that file's blocks in and tune
`keywords` / `locations` to the resume.

Files starting with `_` (e.g. `_template.yaml`) are ignored, so use that prefix
for templates/drafts.

## Running

```bash
python run.py --profile rajni            # one person
python run.py -p rajni -p amit           # several
python run.py --all                      # everyone in this folder (daily default)
python run.py --all --dry-run            # scrape + build digests, no email
python run.py                            # legacy single-user run (root config.yaml)
```

## What's per-person vs shared

| Per person (isolated)                    | Shared (once)                          |
|------------------------------------------|----------------------------------------|
| `data/seen/<name>.json` — new-job memory | SMTP sending account in `.env`         |
| `data/digests/<name>.html` — the digest  | The scraping engine / sources          |
| `email_to` recipient + subject line      | GitHub Actions daily schedule          |

Because each person has their own seen-list, two people searching overlapping
keywords each get their **full** digest — one person's run never hides jobs
from another.
