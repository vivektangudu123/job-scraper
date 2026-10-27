FROM python:3.12-slim

# Unbuffered stdout so run logs stream live in CI (Python buffers by default,
# which is why a local run only prints at the very end).
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first for better layer caching.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Application code. data/, .ui/, venv/ and .git/ are excluded via .dockerignore:
#   - data/  is provided at runtime as a volume (so the seen-list persists)
#   - .ui/   is the legacy local dashboard, not needed for a headless run
COPY jobscraper/ ./jobscraper/
COPY profiles/ ./profiles/
COPY config.yaml run.py ./

# This image is the headless remote runner: don't write the legacy local
# job-tracker. New postings go to Dossier's review queue when DOSSIER_URL and
# SCRAPER_TOKEN are supplied at runtime.
ENV WRITE_TO_TRACKER=false

# SMTP_* / EMAIL_* / DOSSIER_URL / SCRAPER_TOKEN are supplied at runtime
# (docker run -e ... / GitHub Secrets).
CMD ["python", "run.py", "--all"]
