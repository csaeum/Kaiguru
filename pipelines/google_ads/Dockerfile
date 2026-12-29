FROM python:3.15-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY google_ads_client.py geo_mapping.py google_ads_campaigns.py google_ads_keywords.py cron_status.py ./
COPY --from=shared . /app_shared/

# Runs as root until fixed, see #344.
# nosemgrep: dockerfile.security.missing-user.missing-user
CMD ["tail", "-f", "/dev/null"]
