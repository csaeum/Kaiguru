# Agent 2 – SEO-Recherche

FastAPI-Service der von n8n getriggert wird wenn ein Task den Status `researching` erhält.
Analysiert das Briefing von Agent 1 und liefert eine strukturierte Keyword-Analyse für Agent 3.

## Ablauf

```
n8n POST /run → 200 OK sofort
    → briefing_data von Agent 1 lesen
    → Keyword-Clustering + Analyse
    → seo_research_data in cf_tasks schreiben
    → Status → creating (triggert Agent 3 via n8n)
```

## Was Agent 2 liefert

| Feld | Inhalt |
|------|--------|
| `primary_keyword` | Haupt-Keyword (aus Opportunity oder höchste Impressionen) |
| `striking_distance` | Keywords Position 5–20 (größtes Optimierungspotenzial) |
| `page1_keywords` | Keywords bereits auf Seite 1 (Position 1–10) |
| `longtail_cluster` | Keywords die das Primär-Keyword enthalten |
| `ctr_leaks` | Hohe Impressionen + niedrige CTR — Title/Description optimieren |
| `current_h1` / `current_h2` | Aktuelle Seitenstruktur aus Live-Crawl |
| `optimization_goal` | Ziel aus der SEO-Opportunity |
| `dataforseo_keywords` | DataForSEO-Rankings der Task-URL, von Agent 1 gecrawlt (Issue #34/#153), hier nur durchgereicht |
| `competitors` | `null` außer `cf_tasks.analyze_competitors=true` — dann Top-5-Konkurrenten fürs Primär-Keyword inkl. gecrawltem Content der Top 3 (Issue #35/#155) |

## Konkurrenten-Analyse (Issue #35/#155, optional)

Nur wenn `cf_tasks.analyze_competitors=true` (Checkbox in cf-review beim Anlegen der Aufgabe):
- `db.get_competitors_for_keyword()` gleicht das Primär-Keyword gegen `dataforseo_competitor_keywords`
  ab (befüllt von `pipelines/dataforseo/dataforseo_competitors.py`, kuratierte + automatisch
  erkannte Domain-Liste in `/admin/dataforseo` → Konkurrenten)
- Die Top 3 Treffer werden per `agents/agent2/crawler.py::crawl()` (1:1 Kopie von Agent 1s
  Crawler) gecrawlt — liefert Headings + Volltext-Auszug, nicht nur Headings
- Ergebnis landet in `seo_research_data.competitors[].content`, Agent 3 nutzt es über den
  `{{competitor_context}}`-Platzhalter (siehe `docs/prompts.md`)
- Macht Agent 2 spürbar langsamer als den Standardpfad (echte externe HTTP-Calls) — das ist
  erwartet, nicht der schnelle GSC-only-Pfad ohne dieses Flag

## Endpoints

| Method | Path | Beschreibung |
|--------|------|-------------|
| GET | `/health` | Liveness-Check |
| POST | `/run` | Task-Trigger von n8n — `{task_id, tenant, status, task_type}` |

## Umgebungsvariablen

| Variable | Pflicht | Default | Beschreibung |
|----------|---------|---------|-------------|
| `CF_DB_HOST` | — | `v2-postgres` | PostgreSQL Host |
| `CF_DB_PORT` | — | `5432` | PostgreSQL Port |
| `CF_DB_NAME` | ✅ | — | Datenbankname |
| `CF_DB_USER` | ✅ | — | DB-Benutzer |
| `CF_DB_PASSWORD` | ✅ | — | DB-Passwort |
| `TENANT_CREDENTIALS_ENCRYPTION_KEY` | ✅ | — | Fernet-Schlüssel zum Entschlüsseln der pro Mandant hinterlegten DataForSEO-Zugangsdaten aus `shared.tenant_credentials` (Issue #155, `db.get_dataforseo_credential()`) |
| `LOG_LEVEL` | — | `INFO` | Log-Level |
