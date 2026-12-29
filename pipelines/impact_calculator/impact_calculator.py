"""
Impact-Calculator: berechnet fuer jede Content-Optimierung, deren Nach-Fenster
(30/60/90 Tage) bereits vollstaendig vorliegt, eine lesbare GSC-Vorher/Nachher-
Zusammenfassung und schreibt sie nach cf_tasks.impact_summary. Laeuft seit Issue #158
Baustein 5 automatisch fuer jeden aktiven Mandanten (shared.tenants) -- reine DB-zu-DB-
Analyse ohne externe API, braucht deshalb kein Credential aus shared.tenant_credentials.

Liest ausschliesslich <tenant>_cf.optimization_impact (View) - keine eigene
Fenster-/Aggregationslogik, um Duplikate zur View zu vermeiden (Issue #23).

Laeuft taeglich um 07:15 (nach GSC 06:00, nach Opportunity-Detector 07:00).
"""

import sys

from psycopg2.extras import RealDictCursor

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402


def _impact_sql(tenant: str) -> str:
    return f"""
    SELECT task_id, window_days, position_before, position_after, position_improvement,
           ctr_before, ctr_after, ctr_delta_pct_points,
           impressions_before, impressions_after, impressions_delta_pct
    FROM {tenant}_cf.optimization_impact
    WHERE after_window_complete = true
    ORDER BY task_id, window_days
"""


def _fmt_window(row: dict) -> str:
    parts = []
    if row["position_improvement"] is not None:
        parts.append(
            f"Position {row['position_before']}→{row['position_after']} " f"({row['position_improvement']:+.1f})"
        )
    if row["ctr_delta_pct_points"] is not None:
        parts.append(
            f"CTR {row['ctr_before'] * 100:.2f}%→{row['ctr_after'] * 100:.2f}% "
            f"({row['ctr_delta_pct_points'] * 100:+.2f}pp)"
        )
    if row["impressions_delta_pct"] is not None:
        parts.append(f"Impressionen {row['impressions_delta_pct']:+.0f}%")
    return f"{row['window_days']}T: " + ", ".join(parts) if parts else f"{row['window_days']}T: keine Daten"


def build_summaries(rows: list[dict]) -> dict[int, str]:
    by_task: dict[int, list[dict]] = {}
    for r in rows:
        by_task.setdefault(r["task_id"], []).append(r)
    return {task_id: " | ".join(_fmt_window(r) for r in win_rows) for task_id, win_rows in by_task.items()}


@track("impact-daily", "Impact-Berechnung (taeglich)", "0 15 7 * * *")
def main() -> None:
    for tenant in tenant_config.active_tenants():
        tenant_config.safe_slug(tenant)
        try:
            run_tenant(tenant)
        except Exception as exc:
            print(f"[{tenant}] FEHLER, ueberspringe diesen Mandanten: {exc}")


def run_tenant(tenant: str) -> None:
    conn = tenant_config.connect()
    conn.autocommit = False
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(_impact_sql(tenant))
            rows = cur.fetchall()

        summaries = build_summaries(rows)

        with conn.cursor() as cur:
            for task_id, summary in summaries.items():
                cur.execute(
                    f"UPDATE {tenant}_cf.cf_tasks SET impact_summary = %s WHERE id = %s",
                    (summary, task_id),
                )

        conn.commit()
        print(f"[{tenant}] Fertig. {len(summaries)} cf_tasks.impact_summary aktualisiert.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
