# Agent 1 – Datenbriefing

FastAPI-Service der von n8n getriggert wird wenn ein Task den Status `briefing` erhält.
Baut ein dreischichtiges Briefing für Agent 3 (Content-Creator).

## Ablauf

```
n8n POST /run → 200 OK sofort
    → Seite crawlen (httpx + BeautifulSoup)
    → SEO-Kontext aus DWH lesen
    → briefing_data in cf_tasks schreiben
    → Status → researching (triggert Agent 2 via n8n)
```

## Datenschichten

| Schicht | Quelle | Inhalt |
|---------|--------|--------|
| `live_content` | Live-URL crawlen | Title, Meta-Description, H1–H6, ALT-Texte, Body-Text, PDFs |
| `seo_context` | PostgreSQL DWH | Opportunity, GSC-Keywords (90 Tage), Xovi OVI, Matomo (optional) |
| `custom_prompt` | `cf_tasks.custom_prompt` | Menschliche Ergänzung — additiv zum SEO-Kontext |

## Endpoints

| Method | Path | Beschreibung |
|--------|------|-------------|
| GET | `/health` | Liveness-Check |
| POST | `/run` | Task-Trigger von n8n — `{task_id, tenant, status, task_type}` |

## Fehlerbehandlung

- Seite nicht erreichbar → Status `qa_failed`, Meldung in `qa_notes`
- PDF nicht ladbar → Hinweis in `briefing_data.live_content.pdf_texts`, kein Abbruch
- Keine GSC-Daten → `seo_context.gsc_hint` gesetzt, kein Abbruch
- `cf_tasks.notes` wird bewusst **nicht** ins Briefing aufgenommen (interner Kommentar)
- Bilder, PDFs und Notiz aus `cf_product_data` landen je Markt in `briefing_data.product_data`.
  Ein Fehler dabei stoppt das Briefing nicht, eine nicht ladbare PDF-Adresse steht als Hinweis in
  `product_data.pdf_texts`. Erlaubt sind nur http/https auf den Hosts des Mandanten.

## Xovi Keyword-Rankings (Issue #34)

`db.get_xovi_keywords(tenant, url, sales_channel)` liest die neuesten Rankings der Task-URL aus
`xovi_keywords` (befüllt von `pipelines/xovi/xovi_keywords.py`, wöchentlich, Domains + Keyword-Limit
editierbar in cf-review unter `/admin/xovi`) und schreibt sie nach `seo_context.xovi_keywords`
(Liste, sortiert nach Position, leer/fehlend wenn noch keine Daten für die URL vorliegen — kein
Abbruch).

## Bekannte Einschränkungen

- Shopware-Seiten werden via `main.content-main` selektiert. Kein Playwright —
  Shopware ist SSR, httpx reicht. Für JS-heavy Seiten ggf. anpassen.

## Umgebungsvariablen

| Variable | Pflicht | Default | Beschreibung |
|----------|---------|---------|-------------|
| `CF_DB_HOST` | — | `v2-postgres` | PostgreSQL Host |
| `CF_DB_PORT` | — | `5432` | PostgreSQL Port |
| `CF_DB_NAME` | ✅ | — | Datenbankname |
| `CF_DB_USER` | ✅ | — | DB-Benutzer |
| `CF_DB_PASSWORD` | ✅ | — | DB-Passwort |
| `LOG_LEVEL` | — | `INFO` | Log-Level |
