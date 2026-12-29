"""
Schreibt den Cronjob-Status nach shared.cf_cron_status (Administration-Statusseite in cf-review).
Identisch in jedem pipelines/*/-Verzeichnis dupliziert -- die Pipeline-Container haben keine
gemeinsame Package-Struktur (eigenes Dockerfile/requirements.txt je Verzeichnis), daher bewusst
kopiert statt eines gemeinsamen Pakets (Issue: Administration-Statusseite, 2026-07-05).

DB-Zugangsdaten kommen aus /app/.dlt/secrets.toml -- derselben Datei, die jede Pipeline
sowieso schon fuer ihre dlt-Postgres-Destination mounted hat (kein zusaetzlicher
docker-compose-Eintrag noetig).
"""

import functools
import time
import tomllib

import psycopg2


def _db_dsn() -> dict:
    with open("/app/.dlt/secrets.toml", "rb") as f:
        pg = tomllib.load(f)["destination"]["postgres"]["credentials"]
    return dict(
        host=pg["host"], port=pg.get("port", 5432), dbname=pg["database"], user=pg["username"], password=pg["password"]
    )


def _mark_running(job_name: str, label: str, schedule: str) -> None:
    try:
        with psycopg2.connect(connect_timeout=5, **_db_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO shared.cf_cron_status
                    (job_name, label, schedule, status, started_at, finished_at, updated_at)
                VALUES (%s, %s, %s, 'running', clock_timestamp(), NULL, clock_timestamp())
                ON CONFLICT (job_name) DO UPDATE SET
                    label = EXCLUDED.label, schedule = EXCLUDED.schedule,
                    status = 'running', started_at = clock_timestamp(), finished_at = NULL,
                    last_error = NULL, updated_at = clock_timestamp()
            """,
                (job_name, label, schedule),
            )
            conn.commit()
    except Exception as exc:
        print(f"[cron_status] 'running' konnte nicht geschrieben werden: {exc}")


def _mark_finished(job_name: str, status: str, error: str | None, duration: float) -> None:
    try:
        with psycopg2.connect(connect_timeout=5, **_db_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE shared.cf_cron_status
                SET status = %s, finished_at = clock_timestamp(),
                    last_error = %s, last_duration_seconds = %s, updated_at = clock_timestamp()
                WHERE job_name = %s
            """,
                (status, error, duration, job_name),
            )
            conn.commit()
    except Exception as exc:
        print(f"[cron_status] '{status}' konnte nicht geschrieben werden: {exc}")


def track(job_name: str, label: str, schedule: str):
    """Decorator um die main()-Funktion einer Pipeline: schreibt 'running' vor dem Lauf,
    'success'/'error' danach. Status-Tracking darf den eigentlichen Pipeline-Lauf nie zum
    Absturz bringen -- Fehler beim Schreiben werden nur geloggt, nie weitergeworfen."""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            _mark_running(job_name, label, schedule)
            start = time.monotonic()
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                _mark_finished(job_name, "error", str(exc)[:2000], time.monotonic() - start)
                raise
            _mark_finished(job_name, "success", None, time.monotonic() - start)
            return result

        return wrapper

    return decorator
