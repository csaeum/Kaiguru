# Agent 3 – Prompt-Struktur

> Dieses Dokument erklärt wie Agent 3 seine Prompts aufbaut, welche Dateien beteiligt sind und welche Variablen befüllt werden.

---

## Übersicht

Agent 3 arbeitet mit zwei voneinander getrennten Prompt-Typen:

| Typ | Modus | Wann |
|-----|-------|------|
| **Hauptcontent** | `optimize` | DE-Markt oder kein DE-Draft vorhanden |
| **Markt-Ableitung** | `market_derive` | AT/CH/en-INT wenn DE-Draft existiert |
| **Social-Varianten** | `social` | Wenn `create_social_posts=true` |

Alle Prompts werden über `prompts.py` zusammengebaut und via Dify an das LLM übergeben.

---

## 1. Hauptcontent (Modus: optimize)

### System-Prompt

Aufgebaut aus 4 Teilen (in dieser Reihenfolge):

```
1. house_style.txt           — Rolle, Grundregeln, HTML-Vorgaben, Meta-Längen
2. {content_type}.task.txt   — Aufgabenspezifische Anweisung (was erzeugen, für wen)
3. market_profile.extra_prompt — Markt-spezifische Ergänzung aus der DB (optional)
4. Feld-Spec (generiert)     — Liste aller erwarteten Output-Felder mit Vorgaben
```

**Feld-Spec** wird dynamisch aus `field_templates` (DB-Tabelle) generiert:
```
### Pflichtfelder (JSON-Schlüssel → Vorgabe)
meta_title       → 55-60 Zeichen, Hauptkeyword enthalten
meta_description → 150-160 Zeichen, Nutzen + CTA
h1               → H1-Überschrift, Keyword natürlich integriert
description      → Langbeschreibung, valides Shopware-6-HTML (Bootstrap + FA)
...
```

### User-Prompt

Datei: `{content_type}.user.txt`

**Variablen:**

| Variable | Quelle |
|----------|--------|
| `{{locale}}` | `cf_tasks.locale` |
| `{{title}}` | `cf_tasks.title` |
| `{{primary_keyword}}` | `seo_research_data.primary_keyword.keyword`, Fallback `briefing_data.seo_context.primary_keyword` |
| `{{optimization_goal}}` | `seo_research_data.optimization_goal`, Fallback `briefing_data.seo_context.optimization_goal` |
| `{{target_keywords}}` | `seo_research_data.striking_distance` + `.longtail_cluster`, Fallback `briefing_data.seo_context.all_keywords` |
| `{{ctr_leaks}}` | `seo_research_data.ctr_leaks` oder leer |
| `{{current_content}}` | `briefing_data.live_content.body_text` (gekürzt auf 6.000 Zeichen) |
| `{{custom_prompt}}` | `cf_tasks.custom_prompt` (additiv, leer wenn nicht gesetzt) |
| `{{competitor_context}}` | `seo_research_data.competitors[].content` (Issue #35, nur wenn `cf_tasks.analyze_competitors=true`) — Konkurrenten-Headings + Volltext-Auszug (max. 300 Zeichen je Konkurrent) der gecrawlten Konkurrenten (bis zu `COMPETITOR_CRAWL_LIMIT=10`, kuratierte/bestätigte immer vollständig gecrawlt, siehe `agents/agent2/main.py::_enrich_with_competitors()`), explizit als Struktur-/Themen-Referenz formuliert (nicht wörtlich übernehmen). Leer wenn keine Konkurrenzdaten vorhanden. |
| `{{content_gap_context}}` | `seo_research_data.content_gap_synthesis` (2026-07-15) — EIN LLM-Syntheseschritt (`agents/agent2/gap_analysis.py::synthesize_gaps()`) über alle Einzel-Konkurrenzanalysen hinweg, explizit gegen den eigenen Content gespiegelt: fehlende Unterthemen, eigene Stärken, Wortanzahl-Vergleich. Beantwortet "warum ranken die Konkurrenten aktuell vor uns", nicht nur einzelne Zusammenfassungen. Wird auch in cf-review angezeigt (Recherche-Tab, Karte "Content-Lücken-Analyse"), nicht nur an Agent 3 durchgereicht. |
| `{{headings_reserved}}` | `briefing_data.live_content.headings_reserved` (Issue #48, nur `product_page_user`/`category_user`) — Headings aus dem Content-Container, die NICHT im aktuell editierbaren Rohfeld (`description` bzw. aktiven CMS-Editor-Slots) stehen, also fest im Template/Snippet verankert sind (z. B. FAQ-Überschriften, Benefit-Boxen). Agent 3 soll diese nicht duplizieren. Leer wenn Agent 1 den Feld-Abgleich nicht durchführen konnte (fehlende `cms_id` o.ä.). |
| `{{term_context}}` | `seo_research_data.term_context` (Issue #52, erweitert #137) — Begriffs-Disambiguierung aus `cf_term_context` (Match gegen `term` **oder** `synonyms`), damit mehrdeutige Fachbegriffe (z. B. "Chrom") korrekt verwendet werden. Pro Treffer zusätzlich, falls vorhanden: verifiziertes Wikidata-Label (Disambiguierungs-Anker), `facts` (eigene, FAKTENTREUE-relevante Faktenquelle, getrennt von der Anweisung im `context`-Feld) und bekannte Synonyme/regionale Varianten. |
| `{{internal_link_context}}` | `db.get_internal_link_candidates()` (Issue #51-Folgeschritt) — Interne Linkvorschläge aus dem wöchentlichen Sitecrawl-Snapshot, passend zum Primär-Keyword. Wird pro Prompt-Render live nachgeladen, nicht persistiert. |

**Reihenfolge für Blog-Posts** (`sulu_blog`): `{{custom_prompt}}` steht ganz oben, weil neue Blog-Posts oft keinen `current_content` haben und der `custom_prompt` die einzige inhaltliche Richtung liefert.

### Deterministische Nachbearbeitung (nicht vom LLM erzeugt)

Zwei Feldarten werden NICHT wie alle anderen 1:1 aus dem LLM-JSON übernommen, sondern von
`split_main_output()` (`agents/agent3/prompts.py`) nach der Content-Generierung nachträglich
korrigiert:

- **`format="keywords"`-Felder** (z. B. `keywords`): Zwei Instruction-Iterationen (2026-07-15)
  scheiterten daran, das Modell zuverlässig auf im Text vorkommende, nicht-werbliche Begriffe
  festzulegen (Agent 4s QA prüft hart, ob jedes Keyword im generierten Text vorkommt). Der
  Modell-Output für dieses Feld wird jetzt komplett verworfen; `_derive_keywords()` leitet die
  Keywords stattdessen deterministisch ab: zuerst echte Zielkeywords (Primär/Longtail/
  Striking-Distance) die im generierten Text vorkommen, dann häufige kurze Begriffe direkt aus
  dem Text selbst (Stopwort-/Werbe-Adjektiv-Filter). Garantiert QA-Konformität per Konstruktion.
- **`format="plaintext"`-Felder mit `constraints.max_len`** (z. B. `meta_title`,
  `meta_description`, `cf_zusatzfelder_headername`): `_enforce_max_len()` kürzt einen zu langen
  Modell-Output deterministisch an der letzten Wortgrenze. Grund: `meta_title` lag trotz
  `max_len`-Constraint im Prompt in 0 von 18 gemessenen Drafts (30-Tage-Stichprobe) im
  Zielbereich (Ø 73,6 statt 55–60 Zeichen) — Modelle zählen Zeichen unzuverlässig, unabhängig
  von der Instruction-Formulierung.

Beide Fälle folgen derselben Lehre: mechanisch prüfbare Vorgaben (Zeichenlänge, Text-Vorkommen)
werden im Code erzwungen statt dem Modell per Instruction anvertraut.

### Content-Typ → Dateinamen-Mapping

| `cms_type` | `content_type` | Dateien |
|------------|---------------|---------|
| `shopware_product` | `product_page` | `product_page.task.txt` + `product_page.user.txt` |
| `shopware_category` | `category` | `category.task.txt` + `category.user.txt` |
| `shopware_glossary` | `category` | `glossary.task.txt` + `category.user.txt` (Ausnahme, siehe unten) |
| `shopware_blog` | `blog` | `blog.task.txt` + `blog.user.txt` |
| `sulu_page` | `category` | `category.task.txt` + `category.user.txt` (Fallback) |
| `sulu_blog` | `blog` | `blog.task.txt` + `blog.user.txt` |

**Sonderfall `shopware_glossary`** (Issue #137-Folge): einziger `cms_type`, bei dem `content_type` (steuert Feldschema/`field_templates`/User-Prompt) und die tatsächlich geladene Task-Instruktion-Datei auseinanderfallen. `content_type_for("shopware_glossary")` liefert bewusst `"category"` (Feldschema/Discovery/`category.user.txt` werden 1:1 wiederverwendet), aber `render_main_system()` wählt die Task-Datei über den zusätzlichen, separaten `cms_type`-Parameter und `_TASK_FILE_OVERRIDE` — dadurch bekommt `shopware_glossary` sein eigenes `glossary.task.txt` ("erklären statt verkaufen"), ohne eine komplett neue, doppelte Discovery/Feldschema-Pipeline zu brauchen. Bei jeder künftigen Content-Typ-Erweiterung mit „gleiches Feldschema, anderer Ton": dieses Muster (Override nur für die Task-Datei) wiederverwenden statt einen neuen `content_type` anzulegen.

---

## 2. Markt-Ableitung (Modus: market_derive)

Greift wenn `locale` ∈ `{de-AT, de-CH, en-INT}` **und** ein DE-Draft gefunden wurde.

Matching-Reihenfolge in `get_de_draft()`:
1. Primary: `cms_id`-Match (Shopware-UUID, Sales-Channel-unabhängig)
2. Fallback: URL-Match (wenn `cms_id` nicht gesetzt)

### System-Prompt

Datei: `market_derive.system.txt`

Enthält: Duplicate-Content-Regel, Sprach-/Markt-Feinheiten (AT/CH Schreibweise, CHF), HTML-Struktur beibehalten, keine neuen Fakten erfinden.

### User-Prompt

Datei: `market_derive.user.txt`

| Variable | Inhalt |
|----------|--------|
| `{{target_locale}}` | Ziel-Locale (z.B. `de-AT`) |
| `{{source_locale}}` | `de-DE` |
| `{{title}}` | `cf_tasks.title` |
| `{{source_content}}` | JSON des DE-Drafts (alle Felder flach serialisiert) |

---

## 3. Social-Varianten (Modus: social)

Wird nach dem Hauptcontent ausgeführt wenn `cf_tasks.create_social_posts = true`.

### Plattformen (Reihenfolge)

| Plattform | System-Prompt | Länge | Besonderheiten |
|-----------|--------------|-------|----------------|
| `facebook` | `social_facebook.system.txt` | 150–300 Wörter | Link am Ende, 3–5 Hashtags |
| `instagram` | `social_instagram.system.txt` | 100–150 Wörter | Emotional/visuell, Hashtags, kein Direktlink |
| `pinterest` | `social_pinterest.system.txt` | 80–120 Wörter | Keyword-reich, Pin-Titel separat |
| `linkedin` | `social_linkedin.system.txt` | 200–400 Wörter | Professionell, Mehrwert-orientiert |
| `newsletter` | `social_newsletter.system.txt` | 100–150 Wörter Einleitung + CTA | Freigabepflichtig vor Versand |

### User-Prompt (alle Plattformen gleich)

Datei: `social.user.txt`

| Variable | Inhalt |
|----------|--------|
| `{{locale}}` | `cf_tasks.locale` |
| `{{url}}` | `cf_tasks.url` |
| `{{title}}` | `cf_tasks.title` |
| `{{primary_keyword}}` | `seo_research_data.primary_keyword.keyword` |
| `{{main_content}}` | Body-Text des Live-Contents (max. 4.000 Zeichen als Basis) |
| `{{custom_prompt}}` | `cf_tasks.custom_prompt` (additiv) |

Jede Variante landet als separater Draft in `content_drafts` mit:
- `content_type` = `content_type_for(cms_type)` des Hauptcontents (z.B. `product_page`), **nicht** der Plattform-Name
- `platform` = Plattform-Name (z.B. `facebook`)
- `mode = 'social'`, `body_format = 'text'`
- `parent_draft_id` = ID des Hauptcontent-Drafts

**Call-Pacing:** Alle Dify-Aufrufe (Hauptcontent + 5 Social-Varianten = bis zu 6 pro Task) sind
in `agents/agent3/dify.py` auf mindestens `DIFY_MIN_CALL_INTERVAL` Sekunden (Default 5s)
Abstand gedrosselt — sonst greift bei schneller Folge das Mistral-Rate-Limit. Bei Rate-Limit-
Fehlern trotz Drosselung erfolgt zusätzlich ein einmaliger Retry nach 15s.

---

## 4. Eigene Prompts anpassen

### Prompt-Dateien bearbeiten

Die `.txt`-Dateien in `agents/agent3/prompts/` können direkt bearbeitet werden.
Änderungen wirken sofort nach Container-Neustart (kein Image-Rebuild nötig — Bind-Mount).

### Prompt-Texte aus der DB (aktiv, DB-first)

`prompts.py:_read_prompt()` liest zuerst aus `{cf}.prompt_texts` (Primärschlüssel
`prompt_key` = Dateiname ohne Erweiterung, Punkte durch Unterstrich ersetzt, z.B.
`social_facebook.system.txt` → `social_facebook_system`) und fällt nur zurück auf die
Datei, wenn kein DB-Eintrag existiert. Alle 15 Prompts (house_style, 4× task, 4× user,
market_derive system+user, 6× social) sind in `prompt_texts` migriert und damit im
cf-review-Prompt-Admin editierbar, ohne Image-Rebuild.

**Anti-Drift (Issue #83):** Weil die DB "gewinnt", laufen Datei und DB auseinander, wenn eine
`.txt`-Datei nach dem Seed verbessert wird, ohne die DB nachzuziehen — genau das ist mit
`product_page_user`/`category_user`/`blog_user`/`market_derive_user`/`house_style`/`blog_task`
passiert (Monate unbemerkt, siehe Issue #83) und wurde nachträglich korrigiert. Als dauerhafte Gegenmaßnahme hat
`/settings/prompts` pro Zeile einen **„↺ Von Datei zurücksetzen"**-Knopf: er überschreibt die
DB-Zeile mit dem aktuellen Inhalt der zugehörigen `.txt`-Datei. Technisch liest cf-review dafür
`agents/agent3/prompts/` read-only über einen eigenen Bind-Mount
(`review/docker-compose.yml`: `../agents/agent3/prompts:/app/reference_prompts:ro` — separates
Compose-Projekt, daher expliziter Mount statt Shared-Volume). Die Zuordnung
`prompt_key → Dateiname` steht in `main.py::REFERENCE_PROMPT_FILES` und muss bei neuen
Prompt-Dateien manuell ergänzt werden.

### Markt-Profile

Zusätzliche markt-spezifische Anweisungen in `{cf}.market_profiles.extra_prompt` (DE/AT/CH/en-INT).
Werden an den System-Prompt angehängt. Beispiel: österreichische Rechtschreibung, CHF-Hinweis.

### house_style.txt

Enthält die allgemeingültigen Regeln für alle Content-Typen:
- Duplicate-Content-Vermeidung
- Faktentreue — erlaubte Faktenquellen sind `current_content`, der Produktname UND `custom_prompt`
  ("Zusätzliche Anweisung", 2026-07-15 ergänzt: das Freitextfeld für fehlende Daten auf
  Produkt-/Kategorieseite fließt additiv in `custom_prompt` und ist damit eine legitime, vom
  Menschen autorisierte dritte Faktenquelle, keine bloße Vermutung)
- Shopware-6-konformes HTML (Bootstrap + Font Awesome Free)
- Flesch ~70, kurze Absätze
- Meta-Längen (Title 55–60 Z., Description 150–160 Z. — als Ziel in der Instruction; harte
  Obergrenze wird zusätzlich per `_enforce_max_len()` erzwungen, siehe oben)
- JSON-only Ausgabe (kein Codeblock, kein Kommentar)
