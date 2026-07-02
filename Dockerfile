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
#   - data/  is provided at runtime as a volume (so seen_jobs.json persists)
#   - .ui/   is the local dashboard, not needed for a headless email-only run
COPY jobscraper/ ./jobscraper/
COPY config.yaml run.py ./

# This image is the email-only remote runner: don't write the local job-tracker.
ENV WRITE_TO_TRACKER=false

# SMTP_* / EMAIL_* are supplied at runtime (docker run -e ... / GitHub Secrets).
CMD ["python", "run.py"]
