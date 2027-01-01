import datetime
import sys

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402


def _matomo_get(api_url, token, method, idsite, start, end, extra=None):
    params = {
        "module": "API",
        "method": method,
        "idSite": idsite,
        "period": "day",
        "date": f"{start},{end}",
        "format": "JSON",
        "token_auth": token,
        "filter_limit": -1,  # all rows, Matomo cuts off at 100 by default
    }
    if extra:
        params.update(extra)
    resp = requests.post(api_url, data=params, timeout=180)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict) and data.get("result") == "error":
        raise RuntimeError(f"Matomo-Fehler ({method}, idSite {idsite}): {data.get('message')}")
    return data


def fetch_ai_referrals(api_url, token, idsite, start, end):
    """AI Assistant Channel: Menschen, die per Link aus ChatGPT/Perplexity/Copilot etc. kommen."""
    return _matomo_get(api_url, token, "Referrers.getAIAssistants", idsite, start, end)


def fetch_ai_agents_overview(api_url, token, idsite, start, end):
    """Mensch- vs. KI-Agent-Vergleich (AIAgents-Plugin, seit 2026-08-04 aktiv)."""
    return _matomo_get(api_url, token, "AIAgents.get", idsite, start, end)


def fetch_ai_chatbot_requests(api_url, token, idsite, start, end):
    """Seitenzugriffe von KI-Chatbots ohne JS-Ausfuehrung (BotTracking-Plugin,
    seit 2026-08-04 aktiv). flat=1 liefert BotTracking_AIChatbotName/-PageUrl als
    eigene Spalten statt verschachtelter Subtables."""
    return _matomo_get(api_url, token, "BotTracking.getAIChatbotRequests", idsite, start, end, extra={"flat": 1})


def fetch_bot_tracking_overview(api_url, token, idsite, start, end):
    """Aggregatzahlen zu KI-Chatbot-Zugriffen (Issue #188): Requests, akquirierte Besuche,
    CTR, Server-/404-Fehler. Live verifiziert (BotTracking.get), Felder sind additiv genug
    fuer eine tagesgenaue Zeitreihe -- gleiches Muster wie fetch_ai_agents_overview()."""
    return _matomo_get(api_url, token, "BotTracking.get", idsite, start, end)


def fetch_ai_page_discrepancy(api_url, token, idsite, favoured_by):
    """Seiten mit hoher Diskrepanz zwischen menschlichem Traffic und KI-Zitierung
    (Issue #188). discrepancy_score ist ein von Matomo UEBER DEN ANGEFRAGTEN ZEITRAUM
    berechneter Wert, auf Tagesbasis bei diesem Traffic-Volumen bedeutungslos -- deshalb
    bewusst period=range/date=last90 statt der sonst in dieser Datei ueblichen Tagesschleife
    (siehe docs/, Migrations-Kommentar 86). favoured_by: 'human' oder 'ai'."""
    method = (
        "BotTracking.getAIChatbotHumanFavouredPages"
        if favoured_by == "human"
        else "BotTracking.getAIChatbotAIFavouredPages"
    )
    params = {
        "module": "API",
        "method": method,
        "idSite": idsite,
        "period": "range",
        "date": "last90",
        "format": "JSON",
        "token_auth": token,
        "filter_limit": -1,  # all rows, Matomo cuts off at 100 by default
        "flat": 1,
    }
    resp = requests.post(api_url, data=params, timeout=180)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict) and data.get("result") == "error":
        raise RuntimeError(f"Matomo-Fehler ({method}, idSite {idsite}): {data.get('message')}")
    return data


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def bounce_rate(bounce_count, nb_visits):
    return (bounce_count / nb_visits) if (bounce_count is not None and nb_visits) else None


@track("matomo-ai-traffic", "Matomo KI-Sichtbarkeit (taeglich)", "0 50 6 * * *")
def main():
    today = datetime.date.today().isoformat()

    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "matomo")
        if not creds:
            print(f"[{tenant}] keine Matomo-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)
        api_url, token, sites = creds["api_url"], creds["token_auth"], creds["sites"]

        conn = tenant_config.connect()
        conn.autocommit = False
        cur = conn.cursor()

        print(f"[{tenant}] Matomo KI-Sichtbarkeit Lauf (alle Domains, volle Historie)")
        print("  Hinweis: AIAgents/BotTracking sind erst seit 2026-08-04 aktiv -- Tage davor")
        print("  liefern erwartungsgemaess keine bzw. leere Werte, das ist kein Fehler.")

        referral_rows = 0
        agent_rows = 0
        chatbot_rows = 0
        bot_overview_rows = 0
        discrepancy_rows = 0

        for channel, cfg in sites.items():
            idsite, start = cfg["idsite"], cfg["start"]

            # -- AI Assistant Channel (Referrer-Traffic) --
            data = fetch_ai_referrals(api_url, token, idsite, start, today)
            for date_str, rows in data.items():
                if not rows:
                    continue
                for r in rows:
                    assistant_name = r.get("label")
                    if not assistant_name:
                        continue
                    cur.execute(
                        f"""
                        INSERT INTO {tenant}.matomo_ai_referrals
                            (sales_channel, idsite, date, assistant_name, nb_visits, nb_actions)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (sales_channel, date, assistant_name) DO UPDATE SET
                            idsite     = EXCLUDED.idsite,
                            nb_visits  = EXCLUDED.nb_visits,
                            nb_actions = EXCLUDED.nb_actions
                        """,
                        (
                            channel,
                            idsite,
                            date_str,
                            assistant_name,
                            to_int(r.get("nb_visits")),
                            to_int(r.get("nb_actions")),
                        ),
                    )
                    referral_rows += 1

            # -- Mensch vs. KI-Agent Uebersicht --
            data = fetch_ai_agents_overview(api_url, token, idsite, start, today)
            for date_str, m in data.items():
                if not m:
                    continue
                nb_visits_human = to_int(m.get("nb_visits_human"))
                nb_visits_agent = to_int(m.get("nb_visits_ai_agent"))
                if not nb_visits_human and not nb_visits_agent:
                    continue
                cur.execute(
                    f"""
                    INSERT INTO {tenant}.matomo_ai_agents_overview
                        (sales_channel, idsite, date,
                         nb_visits_human, nb_actions_human, bounce_rate_human,
                         nb_visits_ai_agent, nb_actions_ai_agent, bounce_rate_ai_agent)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (sales_channel, date) DO UPDATE SET
                        idsite                = EXCLUDED.idsite,
                        nb_visits_human       = EXCLUDED.nb_visits_human,
                        nb_actions_human      = EXCLUDED.nb_actions_human,
                        bounce_rate_human     = EXCLUDED.bounce_rate_human,
                        nb_visits_ai_agent    = EXCLUDED.nb_visits_ai_agent,
                        nb_actions_ai_agent   = EXCLUDED.nb_actions_ai_agent,
                        bounce_rate_ai_agent  = EXCLUDED.bounce_rate_ai_agent
                    """,
                    (
                        channel,
                        idsite,
                        date_str,
                        nb_visits_human,
                        to_int(m.get("nb_actions_human")),
                        bounce_rate(to_int(m.get("bounce_count_human")), nb_visits_human),
                        nb_visits_agent,
                        to_int(m.get("nb_actions_ai_agent")),
                        bounce_rate(to_int(m.get("bounce_count_ai_agent")), nb_visits_agent),
                    ),
                )
                agent_rows += 1

            # -- KI-Chatbot Seitenzugriffe (fuer Issue #137: Priorisierung nach echtem KI-Traffic) --
            data = fetch_ai_chatbot_requests(api_url, token, idsite, start, today)
            for date_str, rows in data.items():
                if not rows:
                    continue
                for r in rows:
                    chatbot_name = r.get("BotTracking_AIChatbotName")
                    page_url = r.get("BotTracking_PageUrl")
                    if not chatbot_name or not page_url:
                        continue
                    cur.execute(
                        f"""
                        INSERT INTO {tenant}.matomo_ai_chatbot_requests
                            (sales_channel, idsite, date, chatbot_name, page_url, requests)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (sales_channel, date, chatbot_name, page_url) DO UPDATE SET
                            idsite   = EXCLUDED.idsite,
                            requests = EXCLUDED.requests
                        """,
                        (
                            channel,
                            idsite,
                            date_str,
                            chatbot_name,
                            page_url,
                            to_int(r.get("requests")),
                        ),
                    )
                    chatbot_rows += 1

            # -- BotTracking-Aggregat (fuer Issue #188: Requests/Visits/CTR/Fehler) --
            data = fetch_bot_tracking_overview(api_url, token, idsite, start, today)
            for date_str, m in data.items():
                if not m:
                    continue
                cur.execute(
                    f"""
                    INSERT INTO {tenant}.matomo_bot_tracking_overview
                        (sales_channel, idsite, date, requests, acquired_visits,
                         not_found_requests, unique_chatbots, server_error_requests,
                         click_through_rate)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (sales_channel, date) DO UPDATE SET
                        idsite                = EXCLUDED.idsite,
                        requests              = EXCLUDED.requests,
                        acquired_visits       = EXCLUDED.acquired_visits,
                        not_found_requests    = EXCLUDED.not_found_requests,
                        unique_chatbots       = EXCLUDED.unique_chatbots,
                        server_error_requests = EXCLUDED.server_error_requests,
                        click_through_rate    = EXCLUDED.click_through_rate
                    """,
                    (
                        channel,
                        idsite,
                        date_str,
                        to_int(m.get("BotTracking_AIChatbotsRequests")),
                        to_int(m.get("BotTracking_AIChatbotsAcquiredVisits")),
                        to_int(m.get("BotTracking_AIChatbotsNotFoundRequests")),
                        to_int(m.get("BotTracking_AIChatbotsUniqueChatbots")),
                        to_int(m.get("BotTracking_AIChatbotsServerErrorRequests")),
                        m.get("BotTracking_AIChatbotsClickThroughRate"),
                    ),
                )
                bot_overview_rows += 1

            # -- KI-vs-Mensch-Seiten-Diskrepanz (Issue #188): Rolling-90-Tage-Snapshot,
            # kein Tages-Zeitreihen-Design (siehe fetch_ai_page_discrepancy()-Docstring) --
            for favoured_by in ("human", "ai"):
                data = fetch_ai_page_discrepancy(api_url, token, idsite, favoured_by)
                for row in data:
                    page_url = row.get("Actions_PageUrl") or row.get("label")
                    if not page_url:
                        continue
                    cur.execute(
                        f"""
                        INSERT INTO {tenant}.matomo_ai_page_discrepancy
                            (sales_channel, idsite, page_url, favoured_by,
                             unique_human_pageviews, ai_chatbot_requests, discrepancy_score,
                             computed_on)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (sales_channel, page_url, favoured_by) DO UPDATE SET
                            idsite                 = EXCLUDED.idsite,
                            unique_human_pageviews = EXCLUDED.unique_human_pageviews,
                            ai_chatbot_requests    = EXCLUDED.ai_chatbot_requests,
                            discrepancy_score      = EXCLUDED.discrepancy_score,
                            computed_on            = EXCLUDED.computed_on
                        """,
                        (
                            channel,
                            idsite,
                            page_url,
                            favoured_by,
                            to_int(row.get("unique_human_pageviews")),
                            to_int(row.get("ai_chatbot_requests")),
                            row.get("discrepancy_score"),
                            today,
                        ),
                    )
                    discrepancy_rows += 1

            print(f"  -> {channel} (idSite {idsite}) verarbeitet")

        conn.commit()
        cur.close()
        conn.close()
        print(
            f"[{tenant}] Fertig. {referral_rows} AI-Referral-Zeilen, {agent_rows} "
            f"Agent-Uebersicht-Zeilen, {chatbot_rows} Chatbot-Request-Zeilen, "
            f"{bot_overview_rows} BotTracking-Uebersicht-Zeilen, {discrepancy_rows} "
            "KI-vs-Mensch-Diskrepanz-Zeilen verarbeitet (eingefuegt/aktualisiert)."
        )


if __name__ == "__main__":
    main()
