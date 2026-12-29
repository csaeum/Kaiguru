FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY matomo_visits.py matomo_referrers.py matomo_landingpages.py matomo_page_metrics.py matomo_ai_traffic.py matomo_goals.py matomo_page_performance.py matomo_schema.sql cron_status.py ./
COPY --from=shared . /app_shared/

# Runs as root until fixed, see #344.
# nosemgrep: dockerfile.security.missing-user.missing-user
CMD ["tail", "-f", "/dev/null"]
