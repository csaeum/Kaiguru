import datetime
import sys

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402

# Reserved-Value fuer Matomos eigenen Ecommerce-Sonderfall bei Goals.get (kein numerisches Goal).
ECOMMERCE_GOAL_ID = "ecommerceOrder"

LOCALE_TO_CHANNEL = {
    "de-DE": "de",
    "de-AT": "at",
    "de-CH": "ch",
    "en-INT": "international",
    "fr-FR": "fr",
}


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


def fetch_goals_overview(api_url, token, idsite, start, end, goal_id):
    """Site-weite taegliche Uebersicht fuer EIN Goal. Goals.get OHNE idGoal liefert entgegen der
    urspruenglichen Annahme keine Aufschluesselung nach Goal-ID, sondern nur die uber ALLE Goals
    aggregierten Zahlen (live am 2026-08-15 gegen die echte Instanz widerlegt) -- deshalb hier
    wie bei fetch_page_goal() ein Aufruf je Goal-ID, mit explizitem idGoal."""
    return _matomo_get(api_url, token, "Goals.get", idsite, start, end, extra={"idGoal": goal_id})


def fetch_goal_definitions(api_url, token, idsite):
    """Die in Matomo manuell angelegten (Nicht-Ecommerce) Goals einer Site.

    ACHTUNG: Matomo liefert hier je nach Befuellung ZWEI verschiedene Formen -- eine Liste von
    Goal-Objekten, sobald echte Goals existieren, und (historisch bzw. im leeren Fall) ein Dict
    idgoal -> Metadaten. Die Normalisierung passiert in _goal_names(), siehe Issue #279."""
    params = {
        "module": "API",
        "method": "Goals.getGoals",
        "idSite": idsite,
        "format": "JSON",
        "token_auth": token,
        "filter_limit": -1,  # all rows, Matomo cuts off at 100 by default
    }
    resp = requests.post(api_url, data=params, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict) and data.get("result") == "error":
        raise RuntimeError(f"Matomo-Fehler (Goals.getGoals, idSite {idsite}): {data.get('message')}")
    # Bewusst ohne "or {}"-Fallback: genau der hat den Typunterschied Liste/Dict jahrelang
    # verdeckt (leere Liste ist falsy -> wurde still zu einem Dict). _goal_names() behandelt
    # beide Formen und den leeren Fall explizit.
    return data


def site_has_ecommerce(api_url, token, idsite):
    """Ob eine Site Ecommerce-Tracking aktiviert hat (SitesManager.getSiteFromId) -- steuert ob
    zusaetzlich zu den echten Goals auch der Ecommerce-Sonderfall abgefragt wird."""
    params = {
        "module": "API",
        "method": "SitesManager.getSiteFromId",
        "idSite": idsite,
        "format": "JSON",
        "token_auth": token,
        "filter_limit": -1,  # all rows, Matomo cuts off at 100 by default
    }
    resp = requests.post(api_url, data=params, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict) and data.get("result") == "error":
        raise RuntimeError(f"Matomo-Fehler (SitesManager.getSiteFromId, idSite {idsite}): {data.get('message')}")
    return str((data or {}).get("ecommerce")) in ("1", "true", "True")


def _goal_names(defs):
    """Normalisiert die Antwort von Goals.getGoals auf {goal_id (str): Anzeigename}.

    Deckt beide von Matomo gelieferten Formen ab (Issue #279, live verifiziert 2026-09-17):
    eine Liste von Goal-Objekten (je Eintrag 'idgoal' + 'name') und ein Dict
    idgoal -> Metadaten. Leere Antwort (None / [] / {}) ergibt ein leeres Dict."""
    if isinstance(defs, dict):
        pairs = list(defs.items())
    else:
        pairs = [(None, meta) for meta in (defs or [])]
    names = {}
    for gid, meta in pairs:
        meta = meta if isinstance(meta, dict) else {}
        # Im Listenfall steckt die ID nur im Objekt selbst, im Dict-Fall im Schluessel.
        gid = gid if gid is not None else meta.get("idgoal")
        if gid is None:
            continue
        names[str(gid)] = meta.get("name")
    return names


def resolve_goals(api_url, token, idsite):
    """Alle abzufragenden Goal-IDs + Anzeigenamen einer Site: konfigurierte Goals plus
    'ecommerceOrder' falls die Site Ecommerce-Tracking hat."""
    defs = fetch_goal_definitions(api_url, token, idsite)
    names = _goal_names(defs)
    goal_ids = list(names.keys())
    if site_has_ecommerce(api_url, token, idsite):
        goal_ids.append(ECOMMERCE_GOAL_ID)
        names[ECOMMERCE_GOAL_ID] = "Ecommerce"
    return goal_ids, names


def fetch_page_goal(api_url, token, idsite, start, end, url, goal_id):
    """Seitengenaue Conversion-/Umsatzzahlen fuer eine Landingpage-URL + ein einzelnes Goal.
    segment=entryPageUrl==<url> rechnet der GESAMTEN Visit-Conversion die Einstiegsseite zu
    (Session-Attribution, kein Kausalitaetsbeweis -- siehe docs/). Ein Aufruf
    deckt den kompletten Datumsbereich in einer Antwort ab (period=day + Datumsbereich)."""
    return _matomo_get(
        api_url,
        token,
        "Goals.get",
        idsite,
        start,
        end,
        extra={"idGoal": goal_id, "segment": f"entryPageUrl=={url}"},
    )


def load_optimized_urls(tenant):
    """Distinkte (locale, url)-Kombinationen aus optimierten Aufgaben -- Grundlage fuer den
    gezielten, kostenbewussten Pull seitengenauer Conversions. Kein blinder Bulk-Pull moeglich
    (Issue #161 Context: kein Matomo-Report liefert seitengenaue Goal-/Ecommerce-Daten)."""
    conn = tenant_config.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT DISTINCT locale, url FROM {tenant}_cf.content_optimizations " "WHERE url IS NOT NULL")
            return cur.fetchall()
    finally:
        conn.close()


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_percent(v):
    """Matomo liefert conversion_rate als String 'NN %' -> Anteil 0..1."""
    if v is None:
        return None
    pct = to_float(str(v).replace("%", "").strip())
    return (pct / 100.0) if pct is not None else None


@track("matomo-goals", "Matomo Goals/Ecommerce (taeglich)", "0 55 6 * * *")
def main():
    today = datetime.date.today().isoformat()

    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "matomo")
        if not creds:
            print(f"[{tenant}] keine Matomo-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)
        api_url, token, sites = creds["api_url"], creds["token_auth"], creds["sites"]

        optimized_urls = load_optimized_urls(tenant)

        conn = tenant_config.connect()
        conn.autocommit = False
        cur = conn.cursor()

        print(f"[{tenant}] Matomo Goals/Ecommerce Lauf (alle Domains, volle Historie)")
        goal_rows = 0
        page_rows = 0

        for channel, cfg in sites.items():
            idsite, start = cfg["idsite"], cfg["start"]
            goal_ids, goal_names = resolve_goals(api_url, token, idsite)

            # -- Site-weite taegliche Uebersicht, ein Aufruf je Goal (siehe fetch_goals_overview) --
            for goal_id in goal_ids:
                data = fetch_goals_overview(api_url, token, idsite, start, today, goal_id)
                for date_str, m in data.items():
                    if not m:
                        continue
                    cur.execute(
                        f"""
                        INSERT INTO {tenant}.matomo_goals
                            (sales_channel, idsite, date, goal_id, goal_name,
                             conversions, revenue, conversion_rate)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (sales_channel, date, goal_id) DO UPDATE SET
                            idsite          = EXCLUDED.idsite,
                            goal_name       = EXCLUDED.goal_name,
                            conversions     = EXCLUDED.conversions,
                            revenue         = EXCLUDED.revenue,
                            conversion_rate = EXCLUDED.conversion_rate
                        """,
                        (
                            channel,
                            idsite,
                            date_str,
                            goal_id,
                            goal_names.get(goal_id),
                            to_int(m.get("nb_conversions")),
                            to_float(m.get("revenue")),
                            parse_percent(m.get("conversion_rate")),
                        ),
                    )
                    goal_rows += 1

            # -- Seitengenaue Conversions, nur fuer bereits optimierte URLs --
            urls_for_channel = [u for (locale, u) in optimized_urls if LOCALE_TO_CHANNEL.get(locale) == channel]
            for url in urls_for_channel:
                for goal_id in goal_ids:
                    data = fetch_page_goal(api_url, token, idsite, start, today, url, goal_id)
                    for date_str, m in data.items():
                        if not m:
                            continue
                        conversions = to_int(m.get("nb_conversions"))
                        revenue = to_float(m.get("revenue"))
                        if not conversions and not revenue:
                            continue
                        cur.execute(
                            f"""
                            INSERT INTO {tenant}.matomo_page_conversions
                                (sales_channel, idsite, url, date, goal_id, conversions, revenue)
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (sales_channel, url, date, goal_id) DO UPDATE SET
                                idsite      = EXCLUDED.idsite,
                                conversions = EXCLUDED.conversions,
                                revenue     = EXCLUDED.revenue
                            """,
                            (channel, idsite, url, date_str, goal_id, conversions, revenue),
                        )
                        page_rows += 1

            print(
                f"  -> {channel} (idSite {idsite}): {len(goal_ids)} Goal(s), "
                f"{len(urls_for_channel)} optimierte URL(s)"
            )

        conn.commit()
        cur.close()
        conn.close()
        print(
            f"[{tenant}] Fertig. {goal_rows} Goal-Uebersicht-Zeilen, {page_rows} "
            "seitengenaue Conversion-Zeilen verarbeitet (eingefuegt/aktualisiert)."
        )


if __name__ == "__main__":
    main()
