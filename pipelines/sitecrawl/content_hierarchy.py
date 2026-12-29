# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Monthly content hierarchy check (issue #171).

Takes a fixed sample of pages per market and page type from site_pages, lets the Screaming Frog
spider render them (desktop and mobile separately, see content_position.py) and stores where the
key elements sit on the page in site_content_positions.

Own job, not part of the weekly crawl: rendering needs CSS, JavaScript and images, which would
blow the time limit of the weekly crawl and change its configuration. It shares the lock file with
the weekly crawl, so there is never more than one spider run (see crawl_lock.py).

The sample is stable: the URLs with the smallest md5(url) per market and page type. Without a
random choice the same pages are measured every month and the values stay comparable. Every
measurement is a new row (measured_on is part of the key), a second run on the same day updates it.

Manual run (dry run prints and stores nothing):
  docker exec v2-sitecrawl-pipeline python content_hierarchy.py --dry-run [--tenant slug] [--per-type 3]
"""

import argparse
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from content_position import EXPECTED_ELEMENTS, VIEWPORTS, measure  # noqa: E402
from crawl_lock import CrawlLocked, crawl_lock  # noqa: E402
from cron_status import track  # noqa: E402
from screamingfrog import LicenceError, ensure_eula, ensure_licence  # noqa: E402

SAMPLE_PER_TYPE = 10
# Below this share of measured URLs the run counts as unreliable and is reported as an error
MIN_MEASURED_SHARE = 0.5

Sample = list[tuple[str, str, str]]  # (sales_channel, page_type, url)
Row = tuple[str, str, str, str, str, int | None, int | None, int | None, date]


def select_sample(cur, schema: str, per_type: int = SAMPLE_PER_TYPE) -> Sample:
    """Indexable pages with status 200, per market and page type the `per_type` smallest md5(url)."""
    schema = tenant_config.safe_slug(schema)
    cur.execute(
        f"""
        SELECT sales_channel, page_type, url FROM (
            SELECT sales_channel, page_type, url,
                   row_number() OVER (PARTITION BY sales_channel, page_type ORDER BY md5(url)) AS rn
            FROM {schema}.site_pages
            WHERE status_code = 200 AND indexable AND page_type = ANY(%s)
        ) sample
        WHERE rn <= %s
        ORDER BY sales_channel, page_type, rn
        """,
        (list(EXPECTED_ELEMENTS), per_type),
    )
    return [(str(channel), str(page_type), str(url)) for channel, page_type, url in cur.fetchall()]


def build_rows(sample: Sample, viewport: str, measured: dict[str, dict], measured_on: date) -> list[Row]:
    """One row per expected element of every measured URL. y_position None = not found on the page.

    URLs without a measurement produce no rows ("not measured" is something else than "not found").
    """
    rows: list[Row] = []
    for channel, page_type, url in sample:
        result = measured.get(url)
        if result is None:
            continue
        for element in EXPECTED_ELEMENTS[page_type]:
            rows.append(
                (
                    channel,
                    url,
                    page_type,
                    viewport,
                    element,
                    result["elements"].get(element),
                    result["page_height"],
                    result["viewport_height"],
                    measured_on,
                )
            )
    return rows


def store_rows(cur, schema: str, rows: list[Row]) -> None:
    schema = tenant_config.safe_slug(schema)
    cur.executemany(
        f"""
        INSERT INTO {schema}.site_content_positions
            (sales_channel, url, page_type, viewport, element, y_position, page_height, viewport_height, measured_on)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (sales_channel, url, viewport, element, measured_on) DO UPDATE SET
            page_type = EXCLUDED.page_type,
            y_position = EXCLUDED.y_position,
            page_height = EXCLUDED.page_height,
            viewport_height = EXCLUDED.viewport_height
        """,
        rows,
    )


def run_tenant(tenant: str, per_type: int, dry_run: bool) -> None:
    conn = tenant_config.connect()
    try:
        with conn.cursor() as cur:
            sample = select_sample(cur, tenant, per_type)
        if not sample:
            print(f"[{tenant}] keine Seiten mit Seitentyp in site_pages, uebersprungen.")
            return
        urls = [url for _, _, url in sample]
        print(f"[{tenant}] Stichprobe: {len(urls)} Seiten in {len({c for c, _, _ in sample})} Maerkten")

        measured_on = datetime.now(timezone.utc).date()
        rows: list[Row] = []
        problems: list[str] = []
        for viewport in VIEWPORTS:
            measured = measure(urls, viewport)
            if measured is None:
                problems.append(f"{viewport}: Messung fehlgeschlagen")
                continue
            viewport_rows = build_rows(sample, viewport, measured, measured_on)
            share = len({row[1] for row in viewport_rows}) / len(urls)
            print(f"[{tenant}] {viewport}: {len(measured)} von {len(urls)} Seiten gemessen, {len(viewport_rows)} Werte")
            if share < MIN_MEASURED_SHARE:
                problems.append(f"{viewport}: nur {share:.0%} der Seiten gemessen")
            rows.extend(viewport_rows)

        if dry_run:
            for row in rows:
                print("  ", row[0], row[2], row[3], row[4], row[5], row[1])
        elif rows:
            with conn.cursor() as cur:
                store_rows(cur, tenant, rows)
            conn.commit()
            print(f"[{tenant}] {len(rows)} Werte gespeichert ({measured_on})")
        if problems:
            raise RuntimeError("; ".join(problems))
    finally:
        conn.close()


def _run(only_tenant: str | None, per_type: int, dry_run: bool) -> None:
    try:
        ensure_licence()
        ensure_eula()
    except LicenceError as exc:
        raise RuntimeError(f"Screaming Frog: {exc}") from exc

    failed: list[str] = []
    for tenant in tenant_config.active_tenants():
        if only_tenant and tenant != only_tenant:
            continue
        try:
            if not tenant_config.get_credential(tenant, "sitecrawl"):
                print(f"[{tenant}] keine Sitecrawl-Domain-Konfiguration hinterlegt, ueberspringe.")
                continue
            tenant_config.safe_slug(tenant)
            run_tenant(tenant, per_type, dry_run)
        except Exception as exc:  # one tenant must not stop the queue
            print(f"[{tenant}] FEHLER: {exc}")
            failed.append(f"{tenant}: {str(exc)[:200]}")
    if failed:
        raise RuntimeError("Content-Hierarchie-Messung fehlgeschlagen fuer " + "; ".join(failed))


@track("content-positions-monthly", "Content-Hierarchie-Messung (monatlich)", "0 0 18 1 * *")
def _run_tracked(only_tenant: str | None, per_type: int) -> None:
    _run(only_tenant, per_type, dry_run=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Content-Hierarchie-Messung (Issue #171)")
    parser.add_argument("--dry-run", action="store_true", help="messen und ausgeben, nichts speichern")
    parser.add_argument("--tenant", help="nur diesen Mandanten messen")
    parser.add_argument("--per-type", type=int, default=SAMPLE_PER_TYPE, help="Seiten je Markt und Seitentyp")
    args = parser.parse_args()
    if args.per_type < 1:
        parser.error("--per-type muss mindestens 1 sein")

    # The lock sits outside track(): a run aborted by the lock must not overwrite the status
    # entry of the run that is actually still working. A dry run does not touch the status at all.
    try:
        with crawl_lock():
            if args.dry_run:
                _run(args.tenant, args.per_type, dry_run=True)
            else:
                _run_tracked(args.tenant, args.per_type)
    except CrawlLocked as exc:
        print(f"ABBRUCH: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
