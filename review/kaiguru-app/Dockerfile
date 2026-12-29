# Image der Symfony-App (#337), gleiches Muster wie BildWerk: FrankenPHP = PHP mit eingebautem
# Webserver (Caddy). TLS endet vorher an der OPNsense, die App spricht nur HTTP.
#
# Bauen: deploy/build-images.sh (übergibt die Runner-Caches als Kontext "cache").
# Lokal ohne Cache geht auch: docker build -t kaiguru-app review/kaiguru-app

# --- Caches aus der CI (Composer-Pakete, Tailwind). Ohne --build-context cache=... bleibt diese
#     Stufe leer und Composer und Tailwind laden wie gewohnt aus dem Netz. ---
FROM scratch AS cache

# --- Gemeinsame Basis: PHP 8.4 mit den Erweiterungen der App ---
FROM dunglas/frankenphp:1.12.7-php8.4-trixie AS basis

# OPcache ist schon enthalten; pdo_pgsql für PostgreSQL
RUN install-php-extensions pdo_pgsql

# --- Stufe 1: Abhängigkeiten, CSS und Symfony-Cache bauen (Werkzeuge landen nicht im fertigen Image) ---
FROM basis AS bau

COPY --from=composer:2.10.3 /usr/bin/composer /usr/bin/composer
# zip zum Entpacken der Composer-Pakete
RUN install-php-extensions zip

ENV APP_ENV=prod \
    APP_DEBUG=0 \
    COMPOSER_ALLOW_SUPERUSER=1

WORKDIR /app

# Abhängigkeiten zuerst – diese Schicht bleibt im Cache, solange sich composer.lock nicht ändert.
# Nur was in composer.lock steht, ohne Entwicklungspakete und ohne Skripte.
COPY composer.json composer.lock symfony.lock ./
RUN --mount=type=bind,from=cache,target=/cache,rw \
    COMPOSER_CACHE_DIR=/cache/composer \
    composer install --no-dev --no-scripts --no-autoloader --prefer-dist --no-progress --no-interaction

COPY . .
RUN --mount=type=bind,from=cache,target=/cache,rw \
    composer dump-autoload --no-dev --classmap-authoritative \
    && composer check-platform-reqs --no-dev \
    && WERKZEUG_CACHE=/cache/werkzeuge tools/tailwind_werkzeug.sh \
    && bin/console tailwind:build --minify \
    && bin/console asset-map:compile \
    && bin/console cache:warmup \
    && rm -rf var/werkzeuge

# --- Stufe 2: das eigentliche Image ---
FROM basis

ENV APP_ENV=prod \
    APP_DEBUG=0

# Produktions-Einstellungen von PHP plus eigene Werte
RUN cp "${PHP_INI_DIR}/php.ini-production" "${PHP_INI_DIR}/php.ini"
COPY docker/php.ini "${PHP_INI_DIR}/conf.d/zz-kaiguru.ini"
COPY docker/Caddyfile /etc/frankenphp/Caddyfile

# pg_dump und psql für das Anlegen neuer Mandanten (Schemas werden aus dem Referenz-Mandanten geklont).
# Debians eigenes Paket liefert nur Version 17 und pg_dump verweigert den Dienst gegen einen neueren
# Server. Die Hauptversion muss zum Postgres-Image in core/docker-compose.yml passen (18).
RUN apt-get update && apt-get install -y --no-install-recommends curl gnupg lsb-release ca-certificates \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] http://apt.postgresql.org/pub/repos/apt $(lsb_release -cs)-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-18 \
    && apt-get purge -y --auto-remove gnupg lsb-release \
    && rm -rf /var/lib/apt/lists/*

# Eigener Benutzer ohne Root-Rechte. Caddy braucht Schreibrechte in /data und /config.
RUN useradd --uid 10001 --create-home kaiguru \
    && chown -R kaiguru:kaiguru /data/caddy /config/caddy

WORKDIR /app

# Code gehört root und ist für die App nur lesbar; nur var/ (Cache, Logs) darf sie schreiben
COPY --from=bau /app /app
RUN chown -R kaiguru:kaiguru /app/var

USER kaiguru

EXPOSE 8000

# Selbsttest des Images, prüft auch die Datenbankverbindung
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["curl", "--fail", "--silent", "--output", "/dev/null", "http://localhost:8000/healthz"]

CMD ["frankenphp", "run", "--config", "/etc/frankenphp/Caddyfile", "--adapter", "caddyfile"]
