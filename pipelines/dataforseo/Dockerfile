FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY dataforseo_ai_visibility.py dataforseo_keyword_gaps.py dataforseo_client.py dataforseo_smoke_test.py dataforseo_keywords.py own_visibility_index.py dataforseo_etv_backfill.py dataforseo_competitors.py dataforseo_competitor_discovery.py _domains.py dataforseo_backlinks.py dataforseo_lost_backlinks.py dataforseo_keyword_ideas.py cron_status.py ./
COPY --from=shared . /app_shared/

# Runs as root until fixed, see #344.
# nosemgrep: dockerfile.security.missing-user.missing-user
CMD ["tail", "-f", "/dev/null"]
