FROM python:3.15-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY gsc_pipeline.py gsc_daily.py gsc_backfill.py gsc_ai.py gsc_ai_daily.py cron_status.py ./
COPY --from=shared . /app_shared/

# Runs as root until fixed, see #344.
# nosemgrep: dockerfile.security.missing-user.missing-user
CMD ["python", "gsc_daily.py"]
