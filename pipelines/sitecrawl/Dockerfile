FROM python:3.15-slim

# Screaming Frog SEO Spider (Issue #455, ersetzt LibreCrawl). Feste Version mit fest
# eingetragener SHA256-Prüfsumme (geprüft bei jedem Build). Die Lizenz steckt nie im Image,
# sie kommt zur Laufzeit aus SCREAMINGFROG_LICENCE_USER/_KEY (siehe screamingfrog.py).
# Updates: Version und Prüfsumme gemeinsam ändern (sha256sum der .deb-Datei).
ARG SF_VERSION=25.2
ARG SF_SHA256=4f1c0763b346b2150b80cf252eb48ba7aad891348bdb41aee334ad62ebc36a32
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && curl -fsSL -o /tmp/sf.deb \
        "https://download.screamingfrog.co.uk/products/seo-spider/screamingfrogseospider_${SF_VERSION}_amd64.deb" \
    && echo "${SF_SHA256}  /tmp/sf.deb" | sha256sum -c - \
    && apt-get install -y --no-install-recommends /tmp/sf.deb \
    && apt-get purge -y --auto-remove curl \
    && rm -rf /tmp/sf.deb /var/lib/apt/lists/*

# The spider renders pages in its own headless Chromium (content hierarchy check, issue #171). The
# browser itself is downloaded by the spider at runtime into ~/.ScreamingFrogSEOSpider/chrome (bind
# mount), but the slim image lacks the system libraries and fonts it needs. Without them every URL
# fails with "Chromium Rendering Error ... error while loading shared libraries" and the run still
# ends with exit code 0.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libglib2.0-0 libnss3 libgbm1 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 \
        libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libpango-1.0-0 libcairo2 libasound2 \
        libx11-6 libxext6 libxcb1 fonts-liberation fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# sitecrawl.seospiderconfig.json is optional (exported from the desktop, see #455)
COPY sitecrawl.py screamingfrog.py sd_issues.py crawl_store.py crawl_lock.py cron_status.py content_position.py \
     content_hierarchy.py sitecrawl.seospiderconfig* ./
COPY --from=shared . /app_shared/

# Runs as root until fixed, see #344.
# nosemgrep: dockerfile.security.missing-user.missing-user
CMD ["python", "sitecrawl.py"]
