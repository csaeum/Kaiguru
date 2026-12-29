# GSC-Pipeline (Google Search Console → DWH)

Importiert Performance-Daten aus der Google Search Console je Mandant in das Data-Warehouse.

- **Container:** `v2-gsc-pipeline` (`pipelines/docker-compose.yml`)
- **Technik:** Python + [dlt](https://dlthub.com), Google Search Console API
- **Zeitplan:** Ofelia, täglich 06:00 (`gsc_daily.py`, lädt `heute-5 .. heute-2`)

## Was wird abgefragt und wohin geschrieben?

Quelle ist **Search Analytics** (`searchanalytics().query`) mit 25.000 Zeilen pro Seite. Die
Properties kommen je Mandant aus den Zugangsdaten (Feld `properties`, `sales_channel` → Property).
Ziel ist das Schema des jeweiligen Mandanten, geschrieben wird per `merge`:

| Tabelle | Dimensionen | Primary Key |
|---------|-------------|-------------|
| `gsc_page_metrics` | `date`, `page` | `sales_channel, url, date` |
| `gsc_page_queries` | `date`, `page`, `query` | `sales_channel, url, date, query` |

Die Metriken sind in beiden Tabellen `impressions`, `clicks`, `ctr` und `avg_position`.
`gsc_page_queries.rnk` wird nach jedem Lauf per SQL gesetzt (Rang je Seite und Tag nach
Impressionen).

### KI-Daten (Issue #215)

Eigener Job, eigene Tabelle, **nicht dlt**: `gsc_ai.py` ruft dieselbe Abfrage mit `scope=generativeAi` ab und schreibt
per `ON CONFLICT`-Upsert in `gsc_ai_page_metrics` (Migration z20, steht auch in der Klonvorlage). Dimensionen
`date`, `page`, `country`, `device`, Metriken `impressions`, `clicks`, `ctr`, **keine Position und keine Suchanfrage**.
Ein Fehler bei einer Property wird gemeldet, die übrigen laufen weiter, der Job endet dann auf Fehler. Eine Property
ohne Daten ist kein Fehler. Die Zahlen nicht zu `gsc_page_metrics` addieren (siehe `docs/stolperfallen.md`).

## Dateien

| Datei | Zweck |
|-------|-------|
| `gsc_pipeline.py` | Kern: OAuth, dlt-Resources, `run(start, end)` für alle aktiven Mandanten |
| `gsc_daily.py` | Täglicher Lauf |
| `gsc_backfill.py` | Historie: 16 Monate in Monatsblöcken |
| `gsc_ai.py` | KI-Daten (`scope=generativeAi`, Issue #215): Abruf, Upsert, `run(start, end)`. Von Hand: `--backfill` oder `<start> <ende>` |
| `gsc_ai_daily.py` | Täglicher Lauf der KI-Daten, Job `gsc-ai-daily` (06:15) |
| `test_gsc_ai.py` | Tests ohne Netz und Datenbank (`python3 test_gsc_ai.py`) |
| `.dlt/secrets.toml` | Nur Postgres-Zugang, **nicht** im Git (Vorlage: `secrets.toml.example`) |

## Zugangsdaten

OAuth-Zugangsdaten (Scope `webmasters.readonly`) liegen verschlüsselt je Mandant in
`shared.tenant_credentials` (Service `gsc`), nicht in Dateien. Eingetragen werden sie in cf-review.
Wie sie erzeugt werden, steht in im Wiki `administration/zugangsdaten-externe-dienste` unter „Google
(Search Console + Ads teilen sich einen OAuth-Client)“.

> **Vor dem Veröffentlichen des Repos:** Die Git-Historie dieser Datei enthält OAuth-Zugangsdaten
> einer lokalen Entwickler-App. Spätestens bevor das Repo auf GitHub öffentlich wird, müssen das
> `client_secret` neu erzeugt und der `refresh_token` widerrufen werden.

## Bedienung

```bash
# Täglichen Lauf manuell auslösen
docker exec v2-gsc-pipeline python gsc_daily.py

# 16 Monate Historie nachladen (alle aktiven Mandanten)
docker exec v2-gsc-pipeline python gsc_backfill.py
```

GSC liefert maximal ca. 16 Monate Historie.

```bash
# KI-Daten: täglicher Lauf (heute-5 .. heute-2) und Historie ab 2026-05-18
docker exec v2-gsc-pipeline python gsc_ai_daily.py
docker exec v2-gsc-pipeline python gsc_ai.py --backfill
```
