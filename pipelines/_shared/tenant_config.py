"""
Gemeinsames Modul fuer alle Pipelines: laedt aktive Mandanten + deren verschluesselte
Zugangsdaten aus shared.tenants / shared.tenant_credentials (Issue #158 Baustein 5).

Ersetzt die bisherigen statischen [service]-Abschnitte in .dlt/secrets.toml -- nur noch
[destination.postgres.credentials] (reine dlt-Zielverbindung, kein Mandantengeheimnis) bleibt
dort stehen. Eigenes Modul statt Duplizierung der Fernet-Entschluesselung in jeder Pipeline
(analog zu review/cf-review/app/tenant_crypto.py + tenant_registry.py, die die Pipelines nicht
importieren koennen -- getrennter Docker-Build-Context pro Stack).

Postgres-Zielverbindung kommt aus derselben /app/.dlt/secrets.toml, die jede Pipeline sowieso
schon fuer ihre dlt-Destination (bzw. bei Nicht-dlt-Pipelines fuer cron_status.py, siehe dessen
Docstring) mounted hat -- kein zweiter, redundanter Credential-Weg. Nur der Fernet-Schluessel
kommt aus einer eigenen Env-Variable: TENANT_CREDENTIALS_ENCRYPTION_KEY.

Mount-Konvention: jede Pipeline mountet dieses Verzeichnis nach /app_shared (read-only) und
fuegt `sys.path.insert(0, "/app_shared")` vor `import tenant_config` ein -- siehe gsc_pipeline.py
als Referenz.
"""

import json
import os
import re
import tomllib

import psycopg2
from cryptography.fernet import Fernet, InvalidToken

_SLUG_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def safe_slug(tenant_slug: str) -> str:
    """Validiert einen Mandanten-Slug, bevor er in rohes SQL (Tabellen-/Schema-Namen koennen
    nicht per Platzhalter parametrisiert werden) interpoliert wird -- analog zu
    review/cf-review/app/db.py::_safe_schema(). tenant_slug kommt zwar bereits validiert aus
    shared.tenants (tenant_registry.create_tenant() prueft beim Anlegen), zusaetzliche Pruefung
    hier trotzdem als Verteidigung gegen versehentliche Fremd-Strings."""
    if not _SLUG_RE.match(tenant_slug):
        raise ValueError(f"invalid tenant slug: {tenant_slug!r}")
    return tenant_slug


def connect():
    """Verbindung zur selben Postgres-Instanz, in der auch shared.* UND alle {tenant}/{tenant}_cf
    -Schemas liegen ('Eine PostgreSQL fuer alles', siehe docs/architecture.md). Nicht-dlt-Pipelines (Matomo,
    Shopware, XOVI, ...) nutzen diese Funktion auch fuer ihre eigenen Ziel-Schreibvorgaenge --
    kein eigenes Connect-Handling pro Pipeline noetig. Liest dieselbe /app/.dlt/secrets.toml, die
    cron_status.py bereits pro Pipeline-Verzeichnis dupliziert (siehe dessen Docstring)."""
    with open("/app/.dlt/secrets.toml", "rb") as f:
        pg = tomllib.load(f)["destination"]["postgres"]["credentials"]
    return psycopg2.connect(
        host=pg["host"],
        port=pg.get("port", 5432),
        dbname=pg["database"],
        user=pg["username"],
        password=pg["password"],
        connect_timeout=5,
    )


def _fernet() -> Fernet:
    return Fernet(os.environ["TENANT_CREDENTIALS_ENCRYPTION_KEY"].encode())


def active_tenants() -> list[str]:
    """Slugs aller aktiven Mandanten, alphabetisch."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT slug FROM shared.tenants WHERE active ORDER BY slug")
        return [r[0] for r in cur.fetchall()]


def get_credential(tenant_slug: str, service: str) -> dict | None:
    """Entschluesselte Zugangsdaten (+ mandantenspezifische Nicht-Geheimnisse wie
    GSC-Property-URLs, siehe docs/kaiguru/tenant-architecture.md) fuer einen Mandanten/Service.
    None, wenn noch keine Zugangsdaten hinterlegt sind -- Aufrufer muss diesen Fall behandeln
    (Mandant hat den Service z. B. noch nicht eingerichtet)."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT encrypted_value FROM shared.tenant_credentials WHERE tenant_slug = %s AND service = %s",
            (tenant_slug, service),
        )
        row = cur.fetchone()
        if not row:
            return None
    try:
        return json.loads(_fernet().decrypt(bytes(row[0])).decode())
    except InvalidToken as exc:
        raise ValueError(
            f"Zugangsdaten fuer {tenant_slug}/{service} koennen nicht entschluesselt werden "
            "(falscher TENANT_CREDENTIALS_ENCRYPTION_KEY?)"
        ) from exc
