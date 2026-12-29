# Kaiguru

**Geschlossener SEO-Regelkreis: von der Opportunity-Erkennung bis zum veröffentlichten Content — automatisiert über KI-Agenten.**

Kaiguru (Kunstwort aus *Kaizen* + *Meguru*, „der Kreislauf der ständigen Verbesserung")
vereint SEO-Datenanalyse, ein Management-Dashboard und eine KI-Content-Pipeline zu **einem**
Docker-Stack. Das System erkennt selbstständig SEO-Chancen (Striking Distance, CTR-Lecks,
Kannibalisierung, Content-Lücken, verlorene Backlinks …), lässt sie im Board priorisieren und
erzeugt auf Knopfdruck den passenden Content — mehrsprachig, mit Backup und QA-Gate, direkt
zurück ins CMS.

> Aufbau: [`docs/architecture.md`](docs/architecture.md) · Entscheidungen: [`Projekt.md`](Projekt.md) · Installation: [`docs/setup.md`](docs/setup.md)

---

## Der Regelkreis

```
Datenquellen        →  Data Warehouse   →  Management-Layer  →  Content Factory  →  CMS + Social  →  Wirkungsmessung
GSC · DataForSEO        PostgreSQL          cf-review            5 KI-Agenten        Shopware /       GSC · Matomo
Matomo · Shopware       (eine DB für        (Board, Freigabe,    (n8n-orchestriert)  Sulu · Postiz    ┐
Sulu · Sitecrawl        alles)              Trigger)                                                  │
     ▲                                                                                                │
     └────────────────────────────  misst den Effekt, findet die nächste Chance  ──────────────────────┘
```

**Kernproblem, das Kaiguru löst:** In klassischen SEO-Dashboards *sieht* man Chancen, kann sie
aber nicht erfassen, priorisieren oder in Content übersetzen. Kaiguru schließt genau diese
Lücke — und misst danach, ob die Maßnahme gewirkt hat.

---

## Features

### 1. SEO-Daten-Warehouse (`pipelines/`)

Ein PostgreSQL-DWH als einzige Quelle der Wahrheit, täglich/wöchentlich befüllt über
Python-Pipelines ([`dlt`](https://dlthub.com)):

- **Google Search Console** — Impressionen, Klicks, CTR, Position je Seite/Query
- **DataForSEO** (ersetzt XOVI) — eigene Rankings, Sichtbarkeitsindex, Konkurrenzanalyse,
  historische Sichtbarkeit, Keyword-Ideen, Suchintention, Backlink-Profil + verlorene Links,
  KI-Sichtbarkeit (AI-Overview-Zitate)
- **Matomo** — Besuchsmetriken, Landingpages, Ziele/Conversions, KI-Assistenten-Traffic
- **Shopware** — Produkt- und Kategoriedaten, SEO-URLs
- **Sitecrawl** (Screaming Frog) — interne Verlinkung, Orphan Pages, Broken Links, Canonical

### 2. Automatische Opportunity-Erkennung (`pipelines/opportunity_detector/`)

Erkennt und klassifiziert SEO-Chancen ohne manuelles Zutun:

- Striking Distance (Position 4–15), CTR-Lecks, Kannibalisierung
- Content-Lücken ggü. Konkurrenz (`competitor_keyword_gap`)
- Orphan Pages, verlorene Backlinks, veraltete Blog-Posts (Matomo-Decline)
- KI-Zitat-Lücken (`ai_citation_gap`)

Jede Chance wird **pro Locale einzeln** angelegt (DE-Optimierung ≠ AT-Optimierung), mit
Prioritäts-Score.

### 3. Management-App (`review/kaiguru-app/` — Symfony)

Das fehlende Mittelstück:

- **Kanban-Board** für Opportunities und Content-Aufgaben
- Opportunity annehmen → Aufgabe je Locale, `cms_type` + Social-Flag setzen
- **Status-Flow** `open → briefing → researching → creating → qa → review → approved → published`
- Statuswechsel löst per **HTTP POST → n8n** den nächsten Agenten aus (kein Cronjob)
- Draft-Editor, Vorher/Nachher-Vergleich, Freigabe, Papierkorb (Soft-Delete)
- Produktdaten-Pflege, Keyword-Browser, DataForSEO-Auswertungen

### 4. KI-Content-Pipeline (`agents/` — n8n-orchestriert)

Fünf spezialisierte Agenten, CMS-agnostisch aufgebaut:

| Agent | Aufgabe |
|-------|---------|
| **Agent 1** | Live-URL crawlen + dreischichtiges Briefing (Live-Content · SEO-Kontext · Custom-Prompt) |
| **Agent 2** | SEO-/Konkurrenz-Recherche, Content-Gap-Synthese, Suchintention |
| **Agent 3** | Hauptcontent **+** Social-Media-Varianten (Dify + Claude/Mistral) |
| **Agent 4** | Qualitätsprüfung (Pflichtfelder, Längen, Links …) |
| **Agent 5** | CMS-Schreiber — Shopware (Produkt/Kategorie/Glossar/Blog), Sulu folgt in Phase 2 |

**Sicherheitsnetze:** jeder Schreibvorgang zuerst als Snapshot in `content_backups` (rückgängig
machbar); Shopware-Vererbung DE→AT/CH feld- und schlüsselgenau (gemessen, siehe
[`docs/shopware-inheritance.md`](docs/shopware-inheritance.md)); geschützte Felder werden nie
überschrieben; erfundene interne Links werden vor dem Schreiben deterministisch durch echte
Kandidaten ersetzt statt nur per QA-Retry abgefangen; bekannte harte Shopware-Feldlängen-Limits
werden vor dem Schreiben durchgesetzt (Kürzung an Satzgrenze).

### 5. Content-Distribution

Bei `create_social_posts=true` erzeugt Agent 3 zeitgleich Social-Varianten
(Facebook/Instagram/Pinterest/LinkedIn/Newsletter). Nach CMS-Veröffentlichung plant **Postiz**
sie ein. Newsletter bleibt freigabepflichtig.

### 6. Regelkreis-Messung (`pipelines/impact_calculator/`, App)

- Markierung „letzte Optimierung" je Seite
- GSC-Vorher/Nachher-Vergleich
- Auswertungsseiten in der App (Regelkreis, Pipeline-Gesundheit), Sichtbarkeits-Alarm per n8n

---

## Tech-Stack

| Schicht | Technologie |
|---------|-------------|
| Datenpipelines | Python + dlt |
| Data Warehouse | PostgreSQL 18 (eine Instanz für alles) |
| Management-UI | Symfony (kaiguru-app) |
| Workflow-Orchestrierung | n8n |
| KI-Content | Dify + Claude / Mistral |
| Scheduler | Ofelia |
| Auth / SSO | Zitadel (OIDC) |
| Reporting | Seiten in der App, Alarme per n8n |
| CMS | Shopware 6 (Phase 1) · Sulu CMS (Phase 2) |
| Social | Postiz |
| Zugriff | direkte Ports, TLS davor an Firewall oder Reverse-Proxy |

Mandanten-Trennung über PostgreSQL-Schemas. Neue Mandanten legt ein Wizard in der App an.

---

## Repo-Struktur

```
core/         PostgreSQL, Cron (Ofelia), Datenbank-Grundstand und Migrationen
pipelines/    dlt-Pipelines: gsc, bing, dataforseo, google_ads, matomo, shopware, sitecrawl,
              opportunity_detector, impact_calculator
agents/       agent1-agent5 + Dify-Konfiguration
review/       kaiguru-app (Symfony-Management-App)
n8n/          Workflow-Definitionen
ci/           Prüfskripte, gemeinsam für Forgejo und GitHub
deploy/       Build-, Rollout- und Migrationsskripte
docs/         Dauerhafte technische Referenz
```

Jeder Teil ist ein eigener `docker compose`-Stack, verbunden über das externe Netzwerk `v2-net`.

## Schnellstart

```bash
cp .env.example .env          # Secrets und API-Keys eintragen
docker network create v2-net
docker compose -f core/docker-compose.yml up -d
docker compose -f pipelines/docker-compose.yml up -d
docker compose -f review/docker-compose.yml up -d
docker compose -f agents/docker-compose.yml up -d
```

Reihenfolge und Einrichtung im Detail: [`docs/setup.md`](docs/setup.md).

Der Sitecrawl nutzt den Screaming Frog SEO Spider. Dafür brauchst du eine eigene Lizenz. Das
Image mit dem Spider wird nicht veröffentlicht, sondern auf dem Zielsystem gebaut.

## Dokumentation

| Datei | Inhalt |
|-------|--------|
| [`Projekt.md`](Projekt.md) | Projektphase und Entscheidungen |
| [`docs/architecture.md`](docs/architecture.md) | Aufbau |
| [`docs/setup.md`](docs/setup.md) | Installation und Anmeldung |
| [`docs/datamodel.md`](docs/datamodel.md) | Tabellen (Data Warehouse und Management) |
| [`docs/shopware-inheritance.md`](docs/shopware-inheritance.md) | Gemessene Shopware-Vererbungsregeln für Agent 5 |
| [`docs/versioning.md`](docs/versioning.md) | Tags und Releases |

## Mitmachen

Siehe [`CONTRIBUTING.md`](CONTRIBUTING.md). Sicherheitslücken bitte wie in [`SECURITY.md`](SECURITY.md)
beschrieben melden, nicht als öffentliches Issue.

## Lizenz

Copyright (C) 2026 Christian Säum – Web-SEO-Consulting.eu

GNU Affero General Public License v3, siehe [`LICENSE`](LICENSE). Wer eine geänderte Fassung über ein
Netzwerk anbietet, muss deren Quelltext den Nutzern zugänglich machen.
