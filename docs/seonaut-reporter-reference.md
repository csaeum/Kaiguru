# Seonaut — Reporter-Katalog als Referenz

> Stand: 2026-09-03
> Quelle: [github.com/stjudewashere/seonaut](https://github.com/stjudewashere/seonaut) —
> Code direkt ausgewertet (`internal/issues/`, `internal/issues/errors/errors.go`,
> `migrations/0001_init_schema.up.sql` ff.), Commit-Stand Mai 2026.
>
> **Zweck:** Seonaut ist ein Open-Source-Technical-SEO-Auditor (Go, MIT). Es wird **nicht** in
> den Kaiguru-Stack übernommen (kollidiert mit *Eine-PostgreSQL*, *n8n/HTTP-Trigger*,
> *Zitadel-SSO*; keine API; kein JS-Rendering; keine Structured-Data-Validierung). Wertvoll ist
> aber sein **Prüfregel-Katalog** — eine kompakte, erprobte Checkliste für:
> - **#168** (Content-Cluster-Analyse: Seitentyp + Klicktiefe) — v. a. die Depth-Prüfung
> - **#170** (Structured-Data-Erkennung: Site-Audit + Agent-4-QA-Check) — Teil 1 Audit-Report,
>   Teil 2 `agents/agent4/checks.py`-Erweiterung
>
> Diese Datei ist reine Referenz — kein Umsetzungsauftrag. Entscheidungen zu #168/#170 stehen
> in den Issues.

---

## 1. Seonauts Architektur-Prinzip (übertragbar)

Zwei Reporter-Klassen, sauberes Muster für unsere eigene Umsetzung:

| Klasse | Wann | Wie | Beispiele |
|--------|------|-----|-----------|
| **Page-Reporter** (`internal/issues/page/`) | **während** des Crawls, pro Seite isoliert | Callback `func(*PageReport, *html.Node, *http.Header) bool` — Regel trifft zu → Issue | Title zu lang, kein H1, unsichere Formulare |
| **Multipage-Reporter** (`internal/issues/multipage/`) | **nach** dem Crawl über den fertigen Datensatz | reine **SQL-Query** gegen die Crawl-Tabelle, liefert betroffene Seiten-IDs | doppelte Titles, Orphan Pages, Hreflang-Rückverlinkung |

→ Für Kaiguru: Page-Checks passen ins **Agent-4-QA-Gate** (Draft vor Veröffentlichung, #170 Teil 2),
Multipage-Checks passen in den **Site-Audit-Report** (App, über den kompletten
Crawl-Bestand, #170 Teil 1 / #168).

Seonaut priorisiert dreistufig: **1 = Kritisch**, **2 = Alert**, **3 = Warnung**
(`internal/services/issue.go`: `Critical = iota + 1`).

---

## 2. Vollständiger Reporter-Katalog (82 Regeln)

Spalte **Kaiguru**:
`QA` = Kandidat für Agent-4-Draft-Check ·
`Audit` = Kandidat für Site-Audit-Report ·
`✓` = bei uns bereits abgedeckt (Sitecrawl / Pipelines / Agent 1/4) ·
`–` = für unseren Anwendungsfall wenig relevant

### Status / Redirects

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_30x` | Kritisch | Seite antwortet mit 3xx | Audit |
| `ERROR_40x` | Kritisch | Seite antwortet mit 4xx | ✓ (Sitecrawl) |
| `ERROR_50x` | Kritisch | Seite antwortet mit 5xx | ✓ (Sitecrawl) |
| `ERROR_REDIRECT_CHAIN` | Kritisch | Weiterleitungskette (>1 Hop) | ✓ (Sitecrawl, #157) |
| `ERROR_REDIRECT_LOOP` | Kritisch | Weiterleitungsschleife | ✓ (Sitecrawl, #157) |
| `ERROR_TIMEOUT` | Kritisch | Seite lief in Client-Timeout (10 s) | Audit |

### Title

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_EMPTY_TITLE` | Alert | `<title>` fehlt / leer | QA |
| `ERROR_SHORT_TITLE` | Alert | Titel-Länge < 20 Zeichen | QA |
| `ERROR_LONG_TITLE` | Alert | Titel-Länge > 60 Zeichen | QA |
| `ERROR_MULTIPLE_TITLES` | Alert | > 1 `<title>` im `<head>` | QA |
| `ERROR_DUPLICATED_TITLE` | Alert | identischer Titel auf ≥ 2 indexierbaren Seiten (multipage) | Audit |

### Meta Description

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_EMPTY_DESCRIPTION` | Alert | Meta Description fehlt / leer | QA |
| `ERROR_SHORT_DESCRIPTION` | Alert | Länge > 0 und < 80 Zeichen | QA |
| `ERROR_LONG_DESCRIPTION` | Alert | Länge > 160 Zeichen | QA |
| `ERROR_MULTIPLE_DESCRIPTIONS` | Alert | > 1 `<meta name="description">` | QA |
| `ERROR_DUPLICATED_DESCRIPTION` | Alert | identische Description auf ≥ 2 Seiten (multipage) | Audit |

### Indexierbarkeit / Canonical

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_NO_INDEXABLE` | Warnung | `noindex` gesetzt | Audit |
| `ERROR_BLOCKED` | Warnung | durch robots.txt blockiert | Audit |
| `ERROR_NOSNIPPET` | Warnung | `nosnippet`-Direktive | Audit |
| `ERROR_NOIMAGEINDEX` | Warnung | `noimageindex` in robots-Meta | – |
| `ERROR_METAS_IN_BODY` | Alert | Meta-Tags im `<body>` statt `<head>` | QA |
| `ERROR_CANONICALIZED_NON_CANONICAL` | Alert | Canonical zeigt auf Seite, die selbst nicht kanonisch ist | Audit |
| `ERROR_CANONICALIZED_NON_INDEXABLE` | Warnung | Canonical zeigt auf `noindex`-Seite | Audit |
| `ERROR_CANONICAL_REDIRECT` | Alert | Canonical zeigt auf weitergeleitete URL | Audit |
| `ERROR_CANONICAL_ERROR` | Alert | Canonical zeigt auf Fehlerseite | Audit |
| `ERROR_MULTIPLE_CANONICAL_TAGS` | Alert | > 1 Canonical-Tag | QA / Audit |
| `ERROR_RELATIVE_CANONICAL_URL` | Alert | Canonical als relative URL | QA / Audit |
| `ERROR_CANONICAL_MISMATCH` | Alert | Canonical in HTML ≠ Canonical im HTTP-Header | Audit |
| `NO_INDEX_IN_SITEMAP` | Alert | `noindex`-Seite steht in der Sitemap | Audit |
| `BLOCKED_IN_SITEMAP` | Alert | robots-blockierte Seite steht in der Sitemap | Audit |
| `NON_CANONICAL_IN_SITEMAP` | Alert | nicht-kanonische Seite steht in der Sitemap | Audit |
| `ERROR_PAGE_DEPTH` | Warnung | **Klicktiefe > 4** ab Startseite | **Audit → #168** |

### Hreflang (10 Regeln)

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_HREFLANG_RETURN` | Alert | Hreflang nicht bidirektional (kein Rücklink) | **Audit → Locale-Setup** |
| `ERROR_HREFLANG_TO_NON_CANONICAL` | Alert | Hreflang zeigt auf nicht-kanonische Seite | Audit |
| `ERROR_HREFLANG_NO_INDEXABLE` | Warnung | Hreflang zeigt auf `noindex`-Seite | Audit |
| `ERROR_HREFLANG_REDIRECT` | Alert | Hreflang zeigt auf weitergeleitete Seite | Audit |
| `ERROR_HREFLANG_ERROR` | Alert | Hreflang zeigt auf Fehlerseite | Audit |
| `ERROR_HREFLANG_XDEFAULT` | Alert | Hreflang-Cluster ohne `x-default` | Audit |
| `ERROR_HREFLANG_SELF_REFERENCE` | Alert | Hreflang-Cluster ohne Selbstreferenz | Audit |
| `ERROR_HREFLANG_MISMATCHING_LANG` | Alert | `lang`-Attribut ≠ Hreflang-Selbstreferenz | Audit |
| `ERROR_HREFLANG_RELATIVE_URL` | Alert | Hreflang mit relativer URL | Audit |
| `ERROR_MULTIPLE_LANG_REFERENCE` | Alert | Seite in mehreren Sprachen im selben Hreflang-Cluster referenziert | Audit |

### Links

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_TOO_MANY_LINKS` | Warnung | > 100 Links auf der Seite | – |
| `ERROR_INTERNAL_NOFOLLOW` | Warnung | interne Links mit `nofollow` | Audit |
| `ERROR_NOFOLLOW_INDEXABLE` | Alert | `nofollow`-Link auf indexierbare Seite | Audit |
| `ERROR_EXTERNAL_WITHOUT_NOFOLLOW` | Warnung | externe Follow-Links | – |
| `ERROR_HTTP_LINKS` | Alert | Links mit `http://` statt `https://` | QA / Audit |
| `DEAD_END` | Warnung | keine ausgehenden internen/externen Links | Audit |
| `ERROR_EXTERNAL_LINK_REDIRECT` | Warnung | externer Link zeigt auf Redirect (3xx) | ✓ (Sitecrawl `_check_external_link_statuses`) |
| `ERROR_EXTERNAL_LINK_BROKEN` | Warnung | externer Link defekt (< 0 oder > 399) | ✓ (Sitecrawl) |
| `ERROR_LOCALHOST_LINKS` | Alert | Links auf `localhost` / `127.0.0.1` | QA |
| `INCOMING_FOLLOW_NOFOLLOW` | Alert | Seite hat sowohl follow- als auch nofollow-Eingangslinks (multipage) | Audit |
| `ERROR_ORPHAN` | Warnung | keine eingehenden internen Links (multipage) | ✓ (`opportunity_type='orphan_page'`, #51/#116) |
| `ERROR_PAGINATION_LINKS` | Alert | `rel=next`/`rel=prev` als Meta ohne echten `<link>` | – |

### Inhalt / HTML-Qualität

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_LITTLE_CONTENT` | Warnung | < 200 Wörter | QA |
| `ERROR_DUPLICATED_CONTENT` | Alert | exakt identischer Seiteninhalt (multipage, Hash) | Audit |
| `ERROR_NO_H1` | Alert | kein / leeres `<h1>` | QA |
| `ERROR_NOT_VALID_HEADINGS` | Alert | H1–H6 in falscher Reihenfolge | QA |
| `ERROR_DOM_SIZE` | Warnung | > 1500 DOM-Knoten | QA |
| `ERROR_DUPLICATED_ID` | Warnung | doppelte `id`-Attribute im Dokument | QA |
| `ERROR_INCORRECT_MEDIA_TYPE` | Warnung | Media-Type passt nicht zur Datei-Endung | – |

### Bilder

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_IMAGES_NO_ALT` | Alert | `<img>` ohne `alt` | QA |
| `ERROR_LONG_ALT_TEXT` | Alert | `alt`-Text > 100 Zeichen | QA |
| `ERROR_LARGE_IMAGE` | Warnung | Bild > 500 KB | Audit |
| `ERROR_IMG_SIZE_ATTR` | Warnung | `<img>` ohne `width`/`height` (Layout-Shift) | QA |
| `ERROR_PICTURE_MISSONG_IMG` | Alert | `<picture>` ohne `<img>`-Fallback | QA |

### Sprache

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_NO_LANG` | Warnung | `<html>` ohne `lang`-Attribut | QA |
| `ERROR_INVALID_LANG` | Alert | ungültiger `lang`-Wert | QA |

### Schema / Transport / Sicherheit

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_HTTP_SCHEME` | Kritisch | Seite über `http://` erreichbar | Audit |
| `ERROR_HTTP_FORM` | Alert | Formular auf HTTP-Seite | QA |
| `ERROR_INSECURE_FORM` | Alert | Formular-`action` auf `http://` | QA |
| `ERROR_MISSING_HSTS` | Warnung | HSTS-Header fehlt | Audit |
| `ERROR_MISSING_CSP` | Warnung | Content-Security-Policy-Header fehlt | Audit |
| `ERROR_CONTENT_TYPE_OPTIONS` | Warnung | `X-Content-Type-Options`-Header fehlt | Audit |

### Performance / URL-Hygiene

| Regel | Prio | Prüfung | Kaiguru |
|-------|:----:|---------|:-------:|
| `ERROR_SLOW_TTFB` | Alert | Time-to-First-Byte > 800 ms | Audit |
| `ERROR_MISSING_VIEWPORT` | Warnung | kein `<meta name="viewport">` | QA |
| `ERROR_UNDERSCORE_URL` | Warnung | Unterstriche in der URL | – |
| `ERROR_SPACE_URL` | Alert | Leerzeichen in der URL | – |
| `ERROR_MULTIPLE_SLASHES` | Alert | doppelte Slashes im Pfad | – |

---

## 3. Was Seonaut NICHT prüft — die Lücke bleibt bei Screaming Frog (#157)

| Bereich | Seonaut | Konsequenz für Kaiguru |
|---------|---------|------------------------|
| **Structured Data / schema.org (JSON-LD, Microdata, RDFa)** | **gar nicht** — kein Parser, keine Validierung gegen schema.org oder Google-Rich-Results | **#170 bleibt vollständig bei Screaming Frog** — Seonaut liefert hier keinerlei Vorlage |
| **JavaScript-Rendering** | nein (reiner HTTP-Crawler, `renderer.go` ist nur Go-`html/template`) | Shopware-Varianten-/Swatch-Seiten weiter unsichtbar; gleiche Grenze wie LibreCrawl |
| **Klicktiefe als Zahl** | nur binär als Regel „Depth > 4" (`ERROR_PAGE_DEPTH`) | für **#168** brauchen wir den **numerischen** Depth-Wert je URL → Screaming-Frog-Export (`Crawl Depth`-Spalte), nicht Seonauts Ja/Nein-Regel |
| **Seitentyp-Klassifizierung** (Kategorie/Blog/Produkt/Glossar) | nein | **#168** — aus `cf_tasks.cms_type` / Shopware-URL-Struktur selbst ableiten |
| **Kannibalisierung nach Seitentyp** | nein (nur „doppelter Titel/Content") | **#168** — `detect_cannibalization()` erweitern, keine Vorlage aus Seonaut |

---

## 4. Ableitung für die Issues

### #170 Teil 2 — `agents/agent4/checks.py` erweitern

`checks.py` hat aktuell **keinen** Structured-Data-Check. Als QA-Gate über den **Draft** (vor
Agent 5) sind aus dem Katalog zusätzlich preiswert umsetzbar, weil sie rein auf dem
generierten HTML/den Draft-Feldern arbeiten (kein Crawl nötig):

- Title: leer / < 20 / > 60 / mehrfach
- Description: leer / < 80 / > 160 / mehrfach
- `ERROR_NO_H1`, `ERROR_NOT_VALID_HEADINGS` (Überschriften-Reihenfolge)
- `ERROR_LITTLE_CONTENT` (< 200 Wörter) — ggf. strengere Schwelle je `cms_type`
- `ERROR_IMAGES_NO_ALT`, `ERROR_LONG_ALT_TEXT`
- `ERROR_METAS_IN_BODY`, `ERROR_MULTIPLE_CANONICAL_TAGS`, `ERROR_RELATIVE_CANONICAL_URL`
- `ERROR_HTTP_LINKS`, `ERROR_LOCALHOST_LINKS`
- `ERROR_DUPLICATED_ID`, `ERROR_DOM_SIZE`

WARN vs. FAIL analog der bestehenden Check-Konvention in `checks.py` entscheiden. Der
**eigentliche** #170-Kern (Schema-Felder je `cms_type` vorhanden/plausibel) hat in Seonaut
keine Entsprechung und muss eigenständig gebaut werden.

### #170 Teil 1 — Site-Audit-Report (App)

Seonauts Multipage-Muster (SQL über den fertigen Crawl-Datensatz) ist die Blaupause. Kandidaten
aus dem Screaming-Frog-Export (bzw. dem bestehenden Sitecrawl, `site_pages` /
`site_internal_links`):

- doppelte Titles / Descriptions
- Hreflang-Cluster-Fehler (kein `x-default`, keine Selbstreferenz, kein Rücklink,
  `lang`-Mismatch) — **wichtig für unser DE→AT/CH-Setup**
- `noindex`/blockierte/nicht-kanonische Seiten in der Sitemap
- Canonical-Ketten auf Redirect/Fehler/`noindex`
- Orphan Pages (bereits als Opportunity vorhanden — Konsistenz-Check gegen Screaming-Frog-Depth)

### #168 — Klicktiefe + Seitentyp

Seonaut bestätigt nur die **Schwelle** (Depth > 4 als sinnvolle Alert-Grenze). Die Umsetzung
bleibt wie im Issue beschrieben: numerische `Crawl Depth` aus Screaming Frog (#157) in eine
Spalte je Sales-Channel (z. B. `site_pages.click_depth`), Seitentyp aus `cms_type` /
URL-Struktur, `detect_cannibalization()` um die Seitentyp-Verteilung erweitern.

---

## 5. Technische Eckdaten Seonaut (falls doch mal ein Standalone-Blick gewünscht ist)

- **Stack:** Go, MySQL 8.4, Web-UI (ECharts), Docker-Compose, Port 9000, MIT-Lizenz
- **Crawler:** `github.com/temoto/robotstxt` + `oxffaa/gopher-parse-sitemap`; Random-Delay bis
  1500 ms, Client-Timeout 10 s, hartes Limit **20.000 Seiten/Projekt**, folgt Redirects nicht
  automatisch
- **WACZ-Archiv:** Crawl-Zustände werden als `.wacz` gespeichert und sind später „replaybar"
  (ungewöhnlich für OSS) — `internal/services/archive.go`
- **Export:** CSV je Ressourcentyp (interne Links, Bilder, Scripts, CSS) — **keine REST-API,
  kein Webhook**
- **Auth:** eigene User-/Session-Verwaltung, kein OIDC/SSO
- **i18n:** en / es / fa / nl / uk — **kein Deutsch**
- **Wartung:** aktiv, aber ruhig (letzter Commit auf `main` Mai 2026)
