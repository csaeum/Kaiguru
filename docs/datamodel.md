# Datenmodell — SEO-ContentFactory V2

Stand: 2026-06-28 | Schema: `demo` (DWH) + `demo_cf` (Management)

---

## Schemas

| Schema | Zweck |
|--------|-------|
| `demo` | SEO-DWH: GSC, XOVI, Matomo, Shopware-Import (Pipelines) |
| `demo_cf` | ContentFactory-Management: Aufgaben, Drafts, Backups, Opportunities |
| `shared` | Mandantenübergreifend (Phase 2) |

---

## Shared-Schema (`shared`)

### `shared.tenants` — Mandanten-Registry (Issue #158)
`slug` (PK), `display_name`, `active`, `created_at`. Ein Eintrag je Mandant, entsteht über
`tenant_registry.create_tenant()` (Onboarding-Wizard) — Bestandsmandanten, die vor dem Wizard
per SQL angelegt wurden (z. B. `demo`), brauchen einen einmaligen manuellen `INSERT`.

### Klonvorlage `tenant_template` und `tenant_template_cf` (Issue #321)
Kein Mandant, sondern die **einzige Vorlage für neue Mandanten**: Struktur beider Schemas plus allgemeine
Startdaten. Der Wizard klont sie, nie einen echten Mandanten. Gebaut wird sie vom Betreiber mit
`deploy/build-tenant-template.sh` aus den Schemas `demo`/`demo_cf` (auf einer frischen
Datenbank die initialen, auf DEV der echte Mandant). Startdaten in der Vorlage:

| Tabelle | Inhalt |
|---|---|
| `prompt_texts`, `field_blocklist`, `cf_crawl_selectors` | alle Zeilen (`house_style` als Startwert, je Mandant anpassbar) |
| `field_templates` | nur die Standard-Vorlagen (`erlebniswelt = ''`), nie im Shop entdeckte Erlebniswelt-Vorlagen |
| `market_profiles` | je Markt die Schreibregel, `glossary` leer (Marktwörter gehören dem Kunden) |
| `cf_locale_map` | die bekannten Märkte, `sw_language_id` leer (gehört dem Shop des Mandanten) |

Nicht in der Vorlage: Fachbegriffe (`cf_term_context`), Aufgaben, Entwürfe, Backups, alles aus dem Datenlager.
Beim Anlegen wählt der Admin die Märkte, kopiert werden `cf_locale_map` und `market_profiles` nur für diese.

### `shared.schema_migrations`, `shared.migration_targets()` (Issue #321, Migration z18)
`schema_migrations (filename PK, applied_at)` hält fest, welche Datei aus `core/init/` auf dieser Datenbank
gelaufen ist (`deploy/migrate.sh`, einmalig `--baseline` für einen bestehenden Bestand).
`migration_targets()` liefert `(dwh_schema, cf_schema)` für alle registrierten Mandanten, die Vorlage und die
initialen `demo`-Schemas, solange dort kein Mandant registriert ist.

**Konvention ab z19:** Eine Migration, die Mandanten-Tabellen anfasst, läuft als `DO`-Block über diese Funktion
und schreibt Schemanamen nie fest:

```sql
DO $$
DECLARE t record;
BEGIN
    FOR t IN SELECT * FROM shared.migration_targets() LOOP
        EXECUTE format('ALTER TABLE %I.cf_tasks ADD COLUMN IF NOT EXISTS beispiel int', t.cf_schema);
    END LOOP;
END $$;
```

Ältere Dateien (01 bis z17) sprechen fest `demo*` an und bleiben unverändert. Sie bauen nur die Quelle
für die Vorlage. Eine neue Tabelle braucht trotzdem ein ausdrückliches `GRANT`, wenn sie von Anfang an gelesen
werden muss.

### `shared.apply_template_default_acls(slug)` (Issue #321, Migration z18)
`SECURITY DEFINER`-Funktion für den Wizard. Übernimmt die Standardrechte (`pg_default_acl`) der Vorlage auf
`<slug>` und `<slug>_cf`. Arbeitet nur auf Schemas, die dem Aufrufer gehören, nie auf `shared` oder einem
fremden Mandanten. Hintergrund: die App läuft als `cf_review` und darf `ALTER DEFAULT PRIVILEGES FOR ROLE
seo_dwh` nicht selbst ausführen.

### `shared.platform_settings` — Einstellungen der ganzen Plattform (Issue #322, Migration z19)
`(key PK, value, updated_at)`, bisher ein Eintrag: `error_mail_to`, der Empfänger der Fehler-Mail aus dem
n8n-Workflow `cf-status-trigger`. Leer heißt: keine Mail, der Fehler steht trotzdem in `agent_errors`. Der
Betreiber setzt die Adresse je Instanz per `UPDATE` (`docs/setup.md`, Schritt 9.5). Lesen darf nur `n8n_app`,
`grafana_read` bewusst nicht. Der Grund für eine Tabelle statt einer Umgebungsvariablen steht in


### `shared.tenant_credentials` — Zugangsdaten je Mandant/Service (Issue #158, #242)
Primärschlüssel `(tenant_slug, service)` — **eine Zeile je Service**, das komplette
Credential-Set dieses Service liegt als EIN Fernet-verschlüsseltes JSON-Blob in
`encrypted_value bytea` (z. B. `{"client_id": "...", "client_secret": "...", "refresh_token": "..."}`
für `gsc`). `service` ist per CHECK-Constraint auf eine feste Werteliste begrenzt (aktuell `gsc`,
`dataforseo`, `matomo`, `shopware_read`, `shopware_write`, `sitecrawl`, `google_ads`) — ein neuer
Service braucht immer eine Migration (`DROP`/`ADD CONSTRAINT`), nie nur einen Code-Fix. `updated_at`
ist ein einziger Zeitstempel pro ganzer Zeile.

`field_updated_at jsonb` (Issue #242, additiv, Migration 81): Klartext-JSON mit einem
ISO-Zeitstempel je einzelnem Feld-Key (z. B. `{"client_id": "2026-09-12T10:00:00Z"}`) — für die
"zuletzt gespeichert am"-Anzeige pro Feld in der cf-review-Zugangsdaten-UI. Enthält keine Secrets,
unabhängig von `encrypted_value`.

`gsc` und `google_ads` sind **zwei komplett getrennte Zeilen** ohne gemeinsamen Credential-Typ,
obwohl beide denselben Google-OAuth-Client (`client_id`/`client_secret`) nutzen können — bewusste
Entscheidung (Issue #242). Die
cf-review-UI bietet dafür einen Speichern-Button, der `client_id`/`client_secret` serverseitig in
beide Zeilen schreibt; `refresh_token` bleibt strikt pro Service getrennt (unterschiedliche
OAuth-Scopes, ein für Scope A ausgestelltes Refresh Token ist für Scope B ungültig).

**Vier unabhängige Code-Pfade lesen diese Tabelle direkt per Rohquery** (jeder mit eigener
Fernet-Entschlüsselung, kein gemeinsames importierbares Modul über Docker-Build-Kontexte hinweg):
`review/cf-review/app/tenant_registry.py`, `pipelines/_shared/tenant_config.py` (alle
dlt-Pipelines), `agents/agent2/db.py::get_dataforseo_credential()`. Alle drei selektieren
explizit nur `encrypted_value` (nie `SELECT *`) — eine neue, rein additive Spalte wie
`field_updated_at` bleibt für sie unsichtbar und ändert ihr Verhalten nicht. Bei jeder künftigen
Strukturänderung an dieser Tabelle müssen alle vier Stellen einzeln geprüft werden.

---

### `shared.dataforseo_raw_responses` — Vollständige DataForSEO-Antworten (Issue #353)
Eine Zeile je bezahltem Abruf (`cost > 0`) mit `endpoint`, `request`, `response` (beide `jsonb`) und
`cost_usd`. Geschrieben von `dataforseo_client.py::call()`, `agents/agent2/dataforseo.py` und
`add_manual_dataforseo_keyword()` in cf-review. Neue Auswertungen lesen zuerst hier, bevor sie einen
neuen Abruf bezahlen. Sandbox-Antworten kosten nichts und landen deshalb nicht darin.

## SEO-DWH (`demo`)

### `gsc_page_metrics`
Grain: `(sales_channel, url, date)` — tägliche GSC-Seitenmetriken.

| Spalte | Typ | Beschreibung |
|--------|-----|--------------|
| date | date | Datum |
| sales_channel | text | de / at / ch / international |
| url | text | Seiten-URL |
| impressions | bigint | Impressionen |
| clicks | bigint | Klicks |
| ctr | float | Click-Through-Rate |
| avg_position | float | Durchschnittliche Position |

### `gsc_page_queries`
Grain: `(sales_channel, url, date, query)` — Top-Keywords je Seite und Tag.

### `gsc_ai_page_metrics` (Issue #215, Migration z20)
Grain: `(sales_channel, date, url, country, device)` — GSC-Daten zu KI-Funktionen, abgefragt mit `scope=generativeAi`.
Geschrieben von `pipelines/gsc/gsc_ai.py` (täglich, Job `gsc-ai-daily`), nicht über dlt. Die Tabelle steht auch in
`tenant_template`, neue Mandanten bekommen sie mit.

| Spalte | Typ | Beschreibung |
|--------|-----|--------------|
| sales_channel | text | de / at / ch / international |
| date | date | Datum |
| url | text | Seiten-URL |
| country | text | dreistelliger Ländercode in Kleinbuchstaben, wie Google ihn liefert (`deu`, `aut`, `che`) |
| device | text | wie Google es liefert (gesehen: `DESKTOP`, `MOBILE`, `TABLET`) |
| impressions | bigint | Impressionen in KI-Funktionen |
| clicks | bigint | Klicks aus KI-Funktionen |
| ctr | float | Click-Through-Rate |

Es gibt **keine Position** und **keine Suchanfrage** (die API lehnt die Dimension `query` ab). **Nicht zu
`gsc_page_metrics` addieren:** die API sagt nicht, ob die KI-Zahlen dort enthalten sind. Gemessen (DEV, bis 2026-12-12,
je Markt, Tag und Seite): bei allen 13.996 Seite-Tag-Paaren mit KI-Zeile gibt es auch eine Web-Zeile, und KI-Impressionen
und -Klicks sind nie größer als die Web-Werte. Das spricht für „KI ist ein Teil von Web“, ist aber kein Beweis. Die Reihen
stehen getrennt, die App zeigt einen KI-Anteil statt einer Summe. Eine Property ohne KI-Daten (Stand 2026-12-14: `ch`) hat einfach keine Zeilen.

### `xovi_ovi`
**Abgelöst durch `own_visibility_index` (Issue #154).** War im Vorgängersystem XOVIs
wöchentlicher Organic-Visibility-Index (`getStaticOviTrend`). Existiert auf Kaiguru nicht (kein
Migrationspfad für Bestandsdaten).

### `own_visibility_index` (Issue #154)
Grain: `(sales_channel, date)` — eigener, transparenter Sichtbarkeitsindex als Ersatz für XOVIs
OVI. Berechnet in `pipelines/dataforseo/own_visibility_index.py`, wöchentlich direkt im
Anschluss an `dataforseo_keywords.py` — nutzt dieselben bereits abgerufenen Zeilen, kein
zusätzlicher DataForSEO-API-Call und keine zusätzlichen Kosten.

| Spalte | Typ | Beschreibung |
|---|---|---|
| sales_channel | text | de/at/ch/international |
| date | date | Tag des zugrunde liegenden wöchentlichen Keyword-Laufs (neuestes `date` je Channel in `dataforseo_keywords`, nicht zwingend `CURRENT_DATE` — robust gegen manuelle Testläufe an anderen Tagen). Bei reinen `dataforseo_etv`-Backfill-Zeilen (`formula_version=2`) der Monatserste des jeweiligen historischen Monats. |
| keyword_count_current | integer, nullable | Anzahl der in die "aktuell"-Berechnung eingegangenen Keywords. `NULL` bei reinen `dataforseo_etv`-Backfill-Zeilen (kein eigener Score vor #153). |
| total_search_volume_current | bigint, nullable | Summe Suchvolumen aller "aktuell"-Keywords (ungewichtet). |
| visibility_score_current | double precision, nullable | Σ (search_volume × CTR-Gewicht(position)) über die Keywords, bei denen die Domain heute bereits am besten rankt — siehe Formel unten. Kostenlos aus `dataforseo_keywords.py`s bereits abgerufenen Zeilen berechnet (dessen `order_by` ist `rank_group,asc`, DataForSEOs dokumentierter Default). |
| keyword_count_potential / total_search_volume_potential / visibility_score_potential | wie oben, "_potential" | Issue #197: dieselbe Formel, aber auf Basis einer separaten Abfrage mit `order_by=search_volume,desc` — zeigt Potential (höchstes Suchvolumen) unabhängig von aktueller Platzierung. Braucht einen zusätzlichen wöchentlichen Call pro Domain (`own_visibility_index.py::fetch_and_store_potential()`), Score wird in-memory aus den Items berechnet, keine Rohdaten-Persistierung. |
| dataforseo_etv | double precision, nullable | DataForSEOs eigene Estimated-Traffic-Value-Kennzahl (#154-Folge) — reiner Vergleichswert, unabhängig von `keyword_limit`/Sortierung, siehe Abschnitt unten. `NULL` solange nicht abgerufen. |
| formula_version | smallint | `1` = laufende Zeile. `2` = reine `dataforseo_etv`-Backfill-Zeile ohne eigenen Score. |

**Formel:** `visibility_score_* = Σ über alle Keywords des Sales-Channels/Tages von
(search_volume × ctr_gewicht(position))`. `ctr_gewicht` ist eine feste, dokumentierte Tabelle in
`pipelines/_shared/visibility_formula.py::CTR_WEIGHTS` (Positionen 1–10 einzeln, Buckets für
11–20/21–50/51+), grobe Orientierung an öffentlich bekannten organischen CTR-Studien — gemeinsam
genutzt von `own_visibility_index.py` UND der Konkurrenz-Berechnung in `dataforseo_competitors.py`
(Issue #197, vorher dupliziert). **Bewusst nicht DataForSEOs eigene `etv`-Kennzahl übernommen** —
deren CTR-Modell ist nicht offengelegt (dieselbe Vendor-Blackbox, die XOVIs OVI schon war; Issue
#154 will explizit eine eigene, nachvollziehbare Formel). `formula_version` erlaubt eine spätere
Kalibrierung gegen echte GSC-CTR-Daten dieser Domain, ohne bestehende historische Werte
rückwirkend zu verfälschen — dokumentierte, aber noch nicht umgesetzte Ausbaustufe.

**"_current" vs. "_potential" (Issue #197):** `ranked_keywords/live` hat einen von DataForSEO
dokumentierten Default-`order_by` (`ranked_serp_element.serp_item.rank_group,asc` — aktuelle
Bestplatzierung zuerst), **keine** undokumentierte Zufallssortierung. `dataforseo_keywords.py`
nutzt diesen Default explizit (self-dokumentierend, falls DataForSEO ihn je ändert) — dadurch
lässt sich `visibility_score_current` weiterhin **kostenlos** aus dessen bereits abgerufenen
Zeilen berechnen. `visibility_score_potential` (order_by=`search_volume,desc`) braucht dagegen
einen eigenen, zusätzlichen Call — kein Duplikat der Detail-Tabelle `dataforseo_keywords`, nur der
Aggregat-Score wird gespeichert. In der App auf der Seite für den Sichtbarkeitsvergleich nebeneinander dargestellt.

**Historischer Backfill des eigenen `visibility_score` bewusst nicht Teil dieses Issues:**
DataForSEOs `historical_rank_overview`-Endpoint liefert nur aggregierte Positions-Bucket-
Zählungen (kein Suchvolumen pro Keyword) — ein Backfill des eigenen Scores daraus wäre
methodisch nicht 1:1 mit dem laufenden `visibility_score` vergleichbar. Geplant als Teil der
Onboarding-Backfill-Erweiterung, siehe Kommentar in Issue #174.

**`dataforseo_etv`-Vergleichswert (#154-Folge):** DataForSEOs eigene Sichtbarkeits-Kennzahl
(`etv`, Estimated Traffic Value) wird zusätzlich in derselben Tabelle/Zeile mitgespeichert, damit
Grafana beide Werte ohne JOIN im selben Graphen darstellen kann. Bewusst **keine eigene Tabelle**
— beide Werte teilen sich `(sales_channel, date)`. Zwei Schreibpfade, beide **spaltengetrennt per
`ON CONFLICT ... DO UPDATE SET`** (fassen nie `keyword_count`/`total_search_volume`/
`visibility_score` an):
- `own_visibility_index.py::fetch_and_store_etv()` — wöchentlich, ein günstiger
  `dataforseo_labs/google/domain_rank_overview/live`-Call pro aktiver Domain (aktuelle
  Momentaufnahme, kein Item-Loop), schreibt in dieselbe Zeile wie `compute_and_store()`
  (`formula_version=1`).
- `dataforseo_etv_backfill.py` — einmaliger, manueller Lauf (kein Ofelia-Job, per `docker exec`
  zu starten), `dataforseo_labs/google/historical_rank_overview/live` mit explizitem
  `date_from=2020-10-01` (`MIN_DATE_FROM` im Skript, frühester von DataForSEO dokumentierter
  Wert). **Ohne `date_from` liefert die API nur die letzten 6 Monate** (fällt sonst
  stillschweigend auf "heute minus 6 Monate" zurück, live im ersten Backfill-Lauf entdeckt — kein
  Fehler, aber eine falsche Annahme in der ursprünglichen Plan-Formulierung "volle Historie ohne
  Parameter"). Historie ist **monatlich** (`year`+`month`-Integer-Felder je Item, keine
  Wochen-Granularität, kein `date`-String) — Zieldatum ist jeweils der Monatserste. Legt neue
  Zeilen mit `formula_version=2` an, da vor #153-Start (2026-08-15) kein eigener
  `visibility_score` existiert.

**Konfidenz-/Quellenkennzeichnung (Issue #164):** `visibility_score_*` UND `dataforseo_etv` sind
beide DataForSEO-Schätzwerte (basieren auf deren Suchvolumen-Modell), keine echten Messungen wie
GSC-Klicks oder Matomo-Besuche. Konvention: in cf-review markiert das Badge `≈ geschätzt`
(`estimated_badge()`-Makro, lokal in jedem betroffenen Template dupliziert, analog zum
bestehenden `locale_badge()`-Muster) Tabellen-/Card-Header mit DataForSEO-Werten; in Grafana
tragen betroffene Panel-Titel/-Descriptions den Zusatz "(geschätzt)". Betrifft konkret:
`own_visibility_index.visibility_score_*`/`dataforseo_etv`,
`dataforseo_keywords.search_volume`/`.keyword_difficulty`/`.competition`/`.cpc`, dieselben Felder
in `dataforseo_competitor_keywords` UND `dataforseo_competitor_visibility_index`. Nicht betroffen
(echte Messwerte, kein Badge): `position`/`previous_position`/`is_new`/`is_up`/`is_down` (reale
SERP-Beobachtung von DataForSEO), sowie alle GSC-/Matomo-Felder.

### `dataforseo_competitor_visibility_index` (Issue #197)
Grain: `(competitor_id, date)` — Sichtbarkeitsindex je aktivem Konkurrenten
(`dataforseo_competitor_sources.active AND keyword_limit > 0`), Spiegelbild von
`own_visibility_index`. Berechnet/geschrieben in `pipelines/dataforseo/dataforseo_competitors.py`.

| Spalte | Typ | Beschreibung |
|---|---|---|
| competitor_id | bigint | FK auf `dataforseo_competitor_sources.id`, `ON DELETE CASCADE`. |
| date | date | Tag des Wochenlaufs. |
| keyword_count_current / total_search_volume_current / visibility_score_current | wie own_visibility_index | Kostenlos aus den Items des ohnehin abgerufenen `dataforseo_competitor_keywords`-Calls berechnet (`order_by=rank_group,asc`) — kein Zusatz-Call. |
| keyword_count_potential / total_search_volume_potential / visibility_score_potential | wie own_visibility_index | Braucht einen zusätzlichen Call pro Konkurrent und Woche (`order_by=search_volume,desc`), Score in-memory berechnet, keine Rohdaten-Persistierung. |
| new_keyword_count | integer, nullable | Anzahl der gegenüber dem letzten Lauf neu hinzugekommenen Keywords (Set-Differenz vor dem `DELETE FROM dataforseo_competitor_keywords`, bezogen auf die "_current"-Abfrage). Kein volles History-Tracking (bleibt bei der AC aus Issue #155: `dataforseo_competitor_keywords` selbst bleibt DELETE+INSERT ohne Historie) — nur die Differenz-Anzahl wird festgehalten. |
| dataforseo_etv | double precision, nullable | Zusätzlicher, günstiger `domain_rank_overview/live`-Call pro Konkurrent und Woche — unabhängig von der Keyword-Sortierung. |
| formula_version | smallint | Wie own_visibility_index. |

**Warum ein Score allein nicht fair vergleichbar ist:** `visibility_score_*` hängt direkt von
`keyword_limit` ab (mehr getrackte Keywords → tendenziell höherer Score, unabhängig von echter
Marktstärke) — beim ersten Testlauf (Issue #197, 24.08.2026) sah `mitbewerber-d.example` mit nur
20 getrackten Keywords (`visibility_score_current` 821) fast gleichauf mit der eigenen Domain
(100 Keywords, 609), obwohl `dataforseo_etv` (keyword_limit-unabhängig) den Konkurrenten klar
vorne zeigte (4044 vs. 1007). Deshalb zeigt die App zwei getrennte Vergleiche: ETV
(fair vergleichbar, keyword_limit-unabhängig) und den eigenen Sichtbarkeitsindex
(transparente eigene Formel, Keyword-Anzahl explizit mit angezeigt).

### `dataforseo_ai_citations` (Issue #192)
**Nicht belastbar, Job seit #353 abgeschaltet:** Die Abfrage ist eine Volltextsuche und trifft nicht
die AI Overview des Keywords. Von 9.691 Einträgen enthielten 3 % das Keyword in der Frage und 55 %
weder in Frage noch Antwort. Bestehende Zeilen sind nur noch Altdaten.

Grain: `(sales_channel, keyword, date)` — Detail-Ebene je geprüftem Keyword/Woche für den
AI-Sichtbarkeitsindex. Geschrieben in `pipelines/dataforseo/dataforseo_ai_visibility.py`, ein
LLM-Mentions-Call (`ai_optimization/llm_mentions/search/live`) je Keyword, gedeckelt durch
`dataforseo_own_domains.ai_keyword_limit` (editierbar in cf-review /admin/dataforseo — separates
Limit von `keyword_limit`, da deutlich teurer: ~$0,10/Request statt ~$0,00012/Zeile).

| Spalte | Typ | Beschreibung |
|---|---|---|
| sales_channel | text | de/at/ch/international |
| keyword | text | geprüftes Keyword (Top-Keywords aus `dataforseo_keywords`, nach `search_volume` sortiert) |
| date | date | Tag des Laufs |
| ai_overview_present | boolean | Für dieses Keyword existiert überhaupt eine KI-Antwort (Google AI Overview oder ChatGPT) laut LLM-Mentions-Daten |
| cited | boolean | Die eigene Domain ist unter den zitierten Quellen (`sources[].domain`) |
| competitor_domains_cited | text[] | Kuratierte Konkurrenz-Domains (`dataforseo_competitor_sources`), die ebenfalls zitiert werden |
| llm_mentioned | boolean, nullable | Marken-Erwähnung ohne Quellenzitat (`search_scope: brand_entities`) — noch nicht live verifiziert, siehe unten, deshalb aktuell immer `NULL` |
| llm_competitor_mentioned | text[], nullable | Konkurrenz-Marken-Erwähnungen — aus demselben Grund aktuell immer `NULL` |

**Eigenständiges Signal, kein Ersatz für `own_visibility_index`:** misst Zitierfähigkeit in
KI-Antworten (werden wir als Quelle verwendet), nicht organisches Ranking. Ergänzt außerdem die
Matomo-KI-Referrer (`matomo_ai_referrals`, Issue #138) um die andere Blickrichtung — Matomo
zeigt, ob bereits Traffic von KI-Tools ankommt, `dataforseo_ai_citations` zeigt, ob wir überhaupt
zitierfähig sind, auch wenn noch kein messbarer Traffic fließt.

**Was `target: {"keyword": ...}` tatsächlich zurückgibt (live gefunden, Issue #200, 25.08.2026):**
kein Abbild "der AI-Overview-Antwort, die bei einer Google-Suche nach genau diesem Keyword
erscheint", sondern ein Volltext-Treffer über DataForSEOs gesamten überwachten Antwort-Korpus
nach IRGENDEINER Antwort, die den Keyword-Text irgendwo enthält. Beispiel: für `stahlhandschuhe`
liefert die API u. a. eine Antwort zur Frage "twins" (Film + Muay-Thai-Marke) — zitiert, weil der
generierte Text beiläufig "Die in Handarbeit gefertigten Stahlhandschuhe..." erwähnt. Von 100
Items zu `stahlhandschuhe` waren etliche fachfremd (Fstahlmäuse, Brombeeren, Schweißtechnik). Bei
`autostahl` war der Bezug deutlich enger, aber auch dort nicht durchgehend exakt. Es gibt in der
Response KEIN Relevanz-/Rang-Feld zum Ziel-Keyword (geprüfte Item-Keys: `platform`, `model_name`,
`question`, `answer`, `sources`, `brand_entities`, `fan_out_queries`, `search_results`,
`ai_search_volume`, `monthly_searches`, `first_response_at`/`last_response_at`,
`location_code`/`language_code` — keines davon eine Relevanz zum Such-Keyword). `ai_overview_present`/
`cited` bedeuten deshalb praktisch "die Domain wird irgendwo im Korpus im Zusammenhang mit diesem
Keyword-Text erwähnt", nicht "wenn man das googelt, erscheint eine AI Overview mit uns als Quelle".
Auf der cf-review-Detailseite (`dataforseo_ai_detail.html`, siehe unten) wird das per Hinweistext
transparent gemacht, bewusst OHNE Item-Filterung (Entscheidung Christian, 25.08.2026) — der
Nutzer beurteilt Relevanz selbst anhand von Frage/Antwort/Quellen.

**`platform`-Parameter deckt NUR Google AI Overview ab, nicht ChatGPT** (live gegen die Doku
korrigiert, Issue #200 — der ursprüngliche Docstring-Kommentar im Pipeline-Code war falsch):
`platform` akzeptiert genau zwei Werte, `"google"` (Default, hier verwendet) oder `"chat_gpt"`
(eigener, zusätzlich kostenpflichtiger Call, laut Doku nur für US-Standort verfügbar). Aktuell
wird ausschließlich `platform="google"` abgefragt, `model_name` zeigt deshalb immer
`"google_ai_overview"`. Ein `platform="chat_gpt"`-Call ist nicht Teil von #192/#200 — bei Bedarf
eigener Folge-Issue, mit vorherigem Test ob überhaupt Daten für DE/AT/CH-Standorte zurückkommen.

**Badge-Design in cf-review:** ursprünglich (Issue #192) 3 Badges direkt in den normalen
Keyword-Tabellen (`dataforseo_keywords.html`/`dataforseo_keyword_detail.html`). Seit Issue #200
sitzt dort nur noch ein kompaktes "KI"-Link-Badge (Makro `ai_link_badge`, nur sichtbar wenn
Citation-Daten vorliegen) — die eigentlichen 3 Badges (`ai_visibility_badges`-Makro: "KI-Antwort
vorhanden"/"wir zitiert"/"Konkurrent zitiert") zeigt jetzt die neue eigene Liste
`/admin/dataforseo/ai` ("KI's", eigener Rail-Menüpunkt), Klick auf ein Keyword dort führt zur
Detailseite `/admin/dataforseo/ai/detail` mit den rohen Frage/Antwort/Modell/Quellen-Daten aus
`dataforseo_ai_citation_items` (siehe unten). Grund: die 3 Badges machten die normalen
Keyword-Tabellen laut Anwenderfeedback zu unübersichtlich.

`brand_entities` (`search_scope: brand_entities`, das Marken-Erwähnung-ohne-Zitat-Signal) ist
sowohl im echten Live-Call als auch im DataForSEO-eigenen Sandbox-Beispiel und in allen
offiziellen Doku-Beispielen durchgehend `null`, offenbar generell unzuverlässig befüllt
(Support-Anfrage läuft). Statt dieses Signals separat abzubilden,
speist `competitor_domains_cited` (zuverlässig, aus `sources[]`) EIN gemeinsames "Konkurrent
zitiert"-Badge statt zweier redundanter Badges. `llm_mentioned`/`llm_competitor_mentioned`
bleiben im Schema für einen möglichen Nachzügler, falls DataForSEOs Support das Feld erklären
kann.

**Nicht implementiert (dokumentierte, aber bewusst zurückgestellte Ausbaustufe):** ein
zusätzlicher, kostenfreier Signal-Pfad wäre möglich, indem der ohnehin wöchentlich laufende
`dataforseo_keywords.py`-Call um `"item_types": ["organic", "ai_overview_reference"]` erweitert
wird — DataForSEO liefert dabei zusätzlich Items vom Typ `ai_overview_reference`, wenn die
eigene Domain in Googles klassischer (nicht-KI-Chat) SERP-AI-Overview zitiert wird, ohne
zusätzliche Kosten (reitet auf dem bereits budgetierten Call mit). Bewusst nicht umgesetzt, um
den bestehenden, produktiv laufenden dlt-Merge-Resource nicht anzufassen (Multi-Table-Schreiben
aus einer einzelnen dlt-Resource ist nicht ohne Weiteres risikofrei, siehe
`dlt.mark.with_table_name`) — hätte ohnehin dieselbe Korpus-Suche-Einschränkung wie oben
beschrieben, kein Ersatz für eine echte "AI Overview für dieses exakte Keyword"-Messung.

### `dataforseo_ai_citation_items` (Issue #200, Folge zu #192)
Grain: `(sales_channel, keyword, date, item_index)` — Detail-Ebene je einzelnem KI-Antwort-Item
(ein Keyword kann mehrere Items liefern, siehe Erklärung oben). Geschrieben in derselben Pipeline
(`dataforseo_ai_visibility.py::_check_keyword()`/`_store_citation_items()`), kein zusätzlicher
API-Call — die Felder stecken bereits in der für `dataforseo_ai_citations` ohnehin abgerufenen
Antwort, wurden bis #200 nur verworfen. DELETE+INSERT je Lauf (analog
`dataforseo_competitor_keywords`), kein History-Tracking — nur der aktuelle Stand zählt.

| Spalte | Typ | Beschreibung |
|---|---|---|
| sales_channel | text | de/at/ch/international |
| keyword | text | geprüftes Keyword |
| date | date | Tag des Laufs |
| item_index | smallint | Reihenfolge der Items innerhalb der Response (0-basiert) |
| model_name | text, nullable | KI-Modell laut DataForSEO, aktuell immer `"google_ai_overview"` (siehe oben) |
| question | text, nullable | Die Frage, zu der DataForSEO diese Antwort im Korpus zugeordnet hat — nicht zwingend identisch mit dem geprüften Keyword |
| answer | text, nullable | Die generierte Antwort im Klartext (Markdown-artige Formatierung) |
| sources | text[], nullable | Alle in dieser einzelnen Antwort zitierten Domains (normalisiert, ohne `www.`) |

Quelle für die cf-review-Detailseite `/admin/dataforseo/ai/detail` (`db.get_ai_citation_items()`).

### `ai_visibility_index` (Issue #192)
Grain: `(sales_channel, date)` — wöchentliches Aggregat aus `dataforseo_ai_citations`, analog
`own_visibility_index`. Berechnet in
`pipelines/dataforseo/dataforseo_ai_visibility.py::compute_ai_visibility_index()`.

| Spalte | Typ | Beschreibung |
|---|---|---|
| sales_channel | text | de/at/ch/international |
| date | date | Tag des zugrunde liegenden Laufs |
| checked_keywords | integer | Anzahl geprüfter Keywords dieser Woche |
| ai_overview_present_count | integer | Davon: Keywords mit einer KI-Antwort |
| ai_overview_cited_count | integer | Davon: Keywords, in denen die eigene Domain zitiert wird |
| llm_mention_count | integer, nullable | Reserviert für `llm_mentioned`-Aggregation, aktuell immer `NULL` (siehe `dataforseo_ai_citations`) |
| ai_visibility_score | double precision | `ai_overview_cited_count / checked_keywords` — einfacher Anteilswert, bewusst keine CTR-Gewichtung wie bei `own_visibility_index` (Positions-Konzept existiert bei KI-Zitierungen nicht in gleicher Form) |
| formula_version | smallint | `1` (aktuell einzige Formel) |

**Gleiche `(sales_channel, date)`-Grain wie `matomo_ai_referrals`/`matomo_ai_agents_overview`
(Issue #138)** — bewusst so gewählt, damit eine Auswertung beide Kennzahlen ohne zusätzlichen
JOIN nebeneinander darstellen kann.

**Konfidenz-/Quellenkennzeichnung (Issue #164, analog `own_visibility_index`):**
`ai_visibility_score` und alle Zähl-Spalten in `dataforseo_ai_citations`/`ai_visibility_index`
basieren auf DataForSEOs LLM-Mentions-Datenbank (eigenes Crawling/Sampling von KI-Antworten),
keine Live-Messung des tatsächlichen Zustands — Badge `≈ geschätzt` gilt hier ebenfalls.

**Live verifiziert (21.08.2026):** die Response-Struktur von `ai_optimization/llm_mentions/
search/live` wurde per 3 echter Testcalls (Kosten $0,33 gesamt, davon 1 kostenlos via Sandbox)
gegen die reale API bestätigt, inkl. zweier dabei gefundener und gefixter Bugs (`target` muss
ein Array sein, `www.`-Präfix bei zitierten Domains).

**Nutzung in Agent 2/3 (Issue #192, Branch 2):** `agents/agent2/db.py::
get_ai_visibility_for_keywords()` liest die bereits woechentlich vorberechneten Werte
(reiner DB-Read, kein Live-API-Call) für Primär-Keyword + Longtail-Cluster, unconditional/best
effort wie `_enrich_with_term_context()` (`agents/agent2/main.py::_enrich_with_ai_visibility()`).
`agents/agent3/prompts.py::_ai_visibility_block()` baut daraus einen Hinweis-Block NUR für den
Gap-Fall (Konkurrent zitiert, wir nicht) — ist die eigene Domain bereits zitiert, braucht der
Content keine Anpassung, kein Hinweis nötig. Neuer Platzhalter `{{ai_visibility_context}}` in
allen drei `*.user.txt`-Templates (`product_page`, `category`, `blog`).

**Neuer Opportunity-Typ `ai_citation_gap`** (`pipelines/opportunity_detector/
opportunity_detector.py::detect_ai_citation_gap()`): dasselbe Gap-Signal wie oben, aber als
eigene Zeile in `cf_seo_opportunities` statt nur als Prompt-Hinweis — greift auch für Keywords,
zu denen aktuell (noch) keine offene Aufgabe läuft. URL kommt aus `dataforseo_keywords` (letzte
bekannte eigene Ranking-URL für dasselbe Keyword/Sales-Channel); ohne bekannte eigene URL wird
die Zeile übersprungen (`cf_tasks.url` ist Pflichtfeld). CHECK-Constraint-Erweiterung bereits
in Migration 66 vorgezogen (Branch 1).

### `dataforseo_keywords` (Issue #153, Nachfolger von `xovi_keywords`)
Grain: `(sales_channel, keyword, url, date)` — wöchentliche Keyword-Rankings der eigenen Domains
(`pipelines/dataforseo/dataforseo_keywords.py`,
`dataforseo_labs/google/ranked_keywords/live`-Endpoint). `url` ist beim Import normalisiert (ohne
Query-Params/Tracking-IDs), damit Agent 1s Lookup nach der sauberen Task-URL trifft. Reicheres
Schema als das alte XOVI-Pendant: `keyword_difficulty`, `previous_position`,
`is_new`/`is_up`/`is_down` (statt eines einzelnen `trend`-Integers), `competition` = DataForSEO
Competition-Score (0–1).

**`search_intent` (Issue #211, Quelle seit #367):** `text`, nullable, CHECK `informational`/
`navigational`/`commercial`/`transactional`. Seit #367 aus `keyword_data.search_intent_info.
main_intent` derselben `ranked_keywords`-Antwort. Der frühere Zusatzaufruf
`dataforseo_labs/google/search_intent/live` ist gestrichen: Er wurde doppelt bezahlt und
widersprach dem mitgelieferten Wert häufig (Stichprobe in #367, genauer Vergleich in #373).
`NULL` = nicht klassifiziert. Speist die Intent-Badge in cf-review (`dataforseo_keywords.html`,
nur `basis=current`) und — über `agents/agent2/db.py::get_search_intent_for_keywords()` →
`seo_research_data.search_intent` — die Ton-Steuerung von Agent 3
(`agents/agent3/prompts.py::_search_intent_block()`).

**Weitere Felder aus derselben Antwort (Issue #367, Migration 98):** Bis #367 verworfen, kosten
keinen eigenen Aufruf. Noch ohne Leser, vorgesehen für die KI-Auswahl aus #353, die Saisonalität
und den Priorisierungs-Score (#165).

| Spalte | Typ | Quelle in `ranked_keywords` | Zweck |
|---|---|---|---|
| `serp_item_types` | `jsonb` (Liste) | `keyword_data.serp_info.serp_item_types` | SERP-Elemente, z. B. `ai_overview` = Google zeigt eine KI-Antwort |
| `monthly_searches` | `jsonb` (Liste `{year, month, search_volume}`) | `keyword_data.keyword_info.monthly_searches` | Suchvolumen der letzten 12 Monate, Saisonalität |
| `etv` | `double precision` | `ranked_serp_element.serp_item.etv` | geschätzter monatlicher Traffic der eigenen URL |
| `serp_title`, `serp_snippet` | `text` | `ranked_serp_element.serp_item.title` / `.description` | eigener Titel und Snippet in Google, z. B. zur Erklärung von CTR-Lecks |

Bewusst nur in den Rohdaten (`shared.dataforseo_raw_responses`), weil ohne erkennbaren Nutzen:
`se_type`, `last_updated_time`, `check_url`, Sprache und Ort je Keyword, `avg_backlinks_info`,
die leeren Felder `keyword_info_normalized_*` und `clickstream_*`.

**Nutzung in Agent 2/3 (Issue #156):** `search_volume`/`keyword_difficulty`/`competition` flossen
bis #156 nur ins Primär-Keyword von `research_data` — alle anderen Keyword-Listen
(`striking_distance`, `page1_keywords`, `longtail_cluster`, `ctr_leaks`) blieben ohne echte Zahlen
und hatten dadurch keinen Einfluss auf den Agent-3-Content-Prompt. `agents/agent2/research.py::
_enrich_with_dataforseo()` reichert seither JEDES klassifizierte Keyword an (Textmatch gegen
`briefing_data.seo_context.dataforseo_keywords`), `agents/agent3/prompts.py::_kw_list()` rendert
vorhandene Werte als `"keyword (SV x, KD y)"` direkt in den Content-Prompt.

### `dataforseo_own_domains` (Issue #153, Nachfolger von `xovi_own_domains`)
Grain: `(sales_channel)` — Domain-Konfiguration für `dataforseo_keywords.py` (URL-Muster,
Suchmaschine, `keyword_limit` = Anzahl abgerufener Top-Keywords je Lauf, direkt kostenrelevant).
`ai_keyword_limit` (Issue #192) steuert separat, wie viele der Top-Keywords zusätzlich gegen die
deutlich teurere LLM-Mentions-API geprüft werden (siehe `dataforseo_ai_citations`).
`keyword_ideas_limit` (Issue #210) steuert, wie viele der Top-Keywords je Markt als Seeds für die
monatliche Keyword-Ideen-Suche dienen (siehe `dataforseo_keyword_ideas`, `related_keywords`
rechnet pro Seed ab). Alle drei Limits editierbar in cf-review unter `/admin/dataforseo`.

### `dataforseo_competitor_sources` (Issue #35, umbenannt + erweitert in #155)
Grain: `(sales_channel, base_url)` — kuratierte + automatisch erkannte Konkurrenz-Domains,
editierbar in cf-review unter `/admin/dataforseo/competitors/*`. `keyword_limit` = 0 (Default)
heißt: Konkurrent angelegt, aber inaktiv, erst ein Wert > 0 aktiviert die wöchentliche Abfrage
(`pipelines/dataforseo/dataforseo_competitors.py`, `dataforseo_labs/google/ranked_keywords/live`,
Nachfolger von `pipelines/xovi/xovi_competitors.py`, das beim XOVI-Ausbau #158 ersatzlos entfernt
wurde). Neue Spalte `source` (`manual` | `dataforseo_auto`) unterscheidet von Hand angelegte
Konkurrenten von automatisch erkannten (`pipelines/dataforseo/dataforseo_competitor_discovery.py`,
`dataforseo_labs/google/competitors_domain/live`, `exclude_top_domains=true`, pro aktiver eigener
Domain — legt neue Treffer immer mit `keyword_limit=0` an, ein Mensch muss die wöchentliche
Abfrage bewusst aktivieren; manuelle Einträge werden bei erneuten Discovery-Läufen nie
überschrieben, `ON CONFLICT (sales_channel, base_url) DO NOTHING`). Trigger für die Discovery ist
vorerst manuell (`docker exec`) — Automatisierung beim Mandanten-Onboarding ist #174-Scope.

**Status seit #379 (Migration 99):**

| Status | Bedeutung | Wöchentlich abgefragt? |
|---|---|---|
| `candidate` | Von der Erkennung vorgeschlagen, noch nicht bewertet. | nein |
| `confirmed` | Vom Menschen bestätigt. Default, auch für von Hand angelegte Einträge. | ja |
| `rejected` | Vom Menschen verworfen. Wird nie wieder als neu vorgeschlagen. | nein |

- Bei der Migration wurden bestehende Zeilen so übernommen:
  - `active = false` wird `rejected`.
  - `keyword_limit > 0` wird `confirmed`.
  - Alles andere wird `candidate`. Auf DEV waren das 191 Auto-Kandidaten vom 15.08.
- Die Kennzahlen kommen aus `competitors_domain` und bleiben bis zur ersten Erkennung nach Migration 99 leer:

| Spalte | Quelle | Bedeutung |
|---|---|---|
| `intersections` | `intersections` | Anzahl gemeinsamer Keywords |
| `avg_position` | `avg_position` | Ø-Position der Konkurrenz auf den gemeinsamen Keywords |
| `shared_etv` | `competitor_metrics.organic.etv` | Traffic der Konkurrenz auf den gemeinsamen Keywords |
| `own_shared_etv` | `metrics.organic.etv` | eigener Traffic auf denselben Keywords |
| `domain_etv` | `full_domain_metrics.organic.etv` | Traffic der Konkurrenz-Domain insgesamt |
| `domain_keywords` | `full_domain_metrics.organic.count` | Keywords der Konkurrenz-Domain insgesamt |

- `last_seen_at` hält fest, wann die Domain zuletzt in einer Erkennung auftauchte.
- **„Abgehängt“** vergleicht `shared_etv` mit `own_shared_etv`, nicht `domain_etv`.
  - `full_domain_metrics` ist die ganze Domain, bei YouTube oder Amazon riesig, auch ohne Bezug zum eigenen Thema.
  - `domain_etv` dient nur dazu, solche Riesen zu erkennen.
- Die Feldnamen sind gegen eine Antwort aus `sandbox.dataforseo.com` geprüft (Testdaten, kostenlos, gleicher Aufbau). Die erste echte Antwort landet in `shared.dataforseo_raw_responses` und wird vor dem Erkennungs-Job (#379 Schritt 3) noch einmal geprüft.
- `avg_position` gehört laut Sandbox zur Konkurrenz: Der Wert passt zu den Positionen in `competitor_metrics`, nicht zu `metrics`.

### `dataforseo_competitor_keywords` (Issue #35, umbenannt in #155)
Grain: `(competitor_id, keyword)` — rankende Keywords je Konkurrent. Kompletter Ersatz je
Konkurrent bei jedem Lauf (DELETE+INSERT), bewusst kein History-Tracking (AC #155). `competition`
ist wie bei `dataforseo_keywords` 0.0–1.0 (DataForSEO-Skala), NICHT XOVIs alte 0–100-Integer-Skala
(Spalte hieß vorher `competitor_density`, Typ `integer` — in Migration 62 mitkorrigiert). Agent 2
nutzt sie als Domain-Index-**Fallback**, wenn weder die Live-SERP noch kuratierte
`cf_competitor_urls`-Treffer liefern (`agents/agent2/db.py::get_competitors_for_keyword()`).

### `dataforseo_keyword_gaps` (Issue #206)
Grain: `(sales_channel, keyword, competitor_id)` — Keywords, für die ein Konkurrent laut
`dataforseo_competitor_keywords` rankt, die eigene Domain in `dataforseo_keywords` aber **nie**
(nicht nur aktuell nicht) gelistet ist. Reiner SQL-Vergleich (kein zusätzlicher DataForSEO-Call),
`pipelines/dataforseo/dataforseo_keyword_gaps.py`, wöchentlich direkt nach
`dataforseo_competitors.py`. Kompletter Ersatz je Lauf (DELETE+INSERT), kein History-Tracking auf
Item-Ebene, analog `dataforseo_competitor_keywords`. Reproduziert/persistiert exakt dieselbe
`also_own`-Semantik wie die bereits bestehende Badge-Logik in `routes_dataforseo.py`
(`db.get_own_keyword_set()`, Issue #177) — "eigene Domain hat dieses Keyword IRGENDWANN, nicht
zwingend AKTUELL in `dataforseo_keywords`". Sichtbar in cf-review als "Lücke"-Badge im
Konkurrenz-Tab von `/admin/dataforseo/keywords` und als eigene Liste unter
`/admin/dataforseo/gaps` (Filter: Konkurrenz-Position Top 10/20/50/alle, kein
Mindest-Suchvolumen). Kein `keyword_difficulty` (Spalte existiert nur bei `dataforseo_keywords`,
nicht bei `dataforseo_competitor_keywords`).

### `dataforseo_keyword_gap_index` (Issue #206)
Grain: `(sales_channel, date)` — wöchentlicher Verlauf der Lücken-Anzahl je Positions-Schwelle
(`gap_count_top10`/`gap_count_top20`/`gap_count_top50`/`gap_count_all`), append-only, nie
überschrieben. Basis für das Trendpanel "Anzahl Lücken-Keywords im Verlauf" im Deep-Dive-Dashboard
"DataForSEO & Sichtbarkeit" (`gap_band`-Dashboard-Variable wählt die Spalte). Backlog-Folge
#207 (Competitor-Keyword-Gap als neuer Opportunity-Typ) baut auf `dataforseo_keyword_gaps` auf,
nicht auf dieser Index-Tabelle.

**Opportunity-Typ `competitor_keyword_gap`** (`pipelines/opportunity_detector/
opportunity_detector.py::detect_competitor_keyword_gap()`, Issue #207): liest
`dataforseo_keyword_gaps` und legt eine Board-Opportunity je `(sales_channel, keyword)` an,
wenn `competitor_position <= 20` **und** `search_volume >= 100`
(`GAP_MAX_COMPETITOR_POSITION` / `GAP_MIN_SEARCH_VOLUME`). `url` = beste Konkurrenz-Ranking-URL
als Referenz (pro Keyword eindeutig → eine Board-Karte je Gap; `cf_seo_opportunities` gruppiert
im Board nach `(locale, url)`, die eigene Startseite würde alle Gaps eines Markts zu einer
Karte kollabieren). `avg_position` trägt die Konkurrenzposition, `impressions` das Suchvolumen
(gleiche Feld-Umwidmung wie `ai_citation_gap`). Die `priority`-Spalte wird gesetzt: `high` =
Konkurrent Top-10 (`GAP_HIGH_MAX_POSITION`), sonst `medium` bei Suchvolumen ≥ 250
(`GAP_MEDIUM_MIN_VOLUME`), sonst `low`. CHECK-Constraint + `priority`-Spalte in Migration 73.
Beim Annehmen trägt der Mensch im Dialog die **eigene** Ziel-URL ein (das URL-Feld startet für
diesen Typ leer).

### `dataforseo_backlinks_summary` (Issue #208)
Grain: `domain` (PRIMARY KEY) — aktuelles Backlink-Profil je eigener Domain + getracktem
Konkurrenten. Quelle: DataForSEO `backlinks/summary/live` (global, **keine** location/language),
`pipelines/dataforseo/dataforseo_backlinks.py`, **monatlicher** Cron (1. des Monats 04:00, eigener
Zeitplan — nicht in der wöchentlichen DataForSEO-Kette). Kosten gegen echten Testcall verifiziert
(`example.de`, 2026-08-29): **$0,024036/Call**. Zeile wird je Domain je Lauf ersetzt
(DELETE+INSERT je `domain`); verwaiste Zeilen (deaktivierte eigene Domain) werden zu Beginn
entfernt, Konkurrenten räumt die FK `ON DELETE CASCADE` auf `dataforseo_competitor_sources`.
`CHECK ((sales_channel IS NOT NULL) <> (competitor_id IS NOT NULL))` — genau eine Quelle je Zeile.
`rank` = DataForSEOs Autoritäts-Score (Skala 0–1000, `rank_scale`-Default). **Kein natives
`dofollow`-Feld** — dofollow-Domains werden in der UI abgeleitet (`referring_domains −
referring_domains_nofollow`). `referring_links_types` / `referring_links_attributes` als jsonb;
die übrigen Verteilungen (`_tld`/`_countries`/`_platform_types`/`_semantic_locations`) bewusst
weggelassen → Backlog #209. Konkurrenz erscheint hier, sobald sie in cf-review
`active AND keyword_limit > 0` hat (derselbe Satz wie `dataforseo_competitors.py`).
Ziel-Domains werden vor dem Call **nach Domain dedupliziert** (ein Konkurrent, der für mehrere
Märkte hinterlegt ist, führt zu mehreren `dataforseo_competitor_sources`-Zeilen mit derselben
Domain — `backlinks/summary/live` ist domain-global, also nur ein Call). Der gespeicherte
`competitor_id` verweist dann auf die Zeile mit der kleinsten `id`.

### `dataforseo_backlinks_index` (Issue #208)
Grain: `(domain, date)` — append-only Monatsverlauf des Backlink-Profils, nie überschrieben (nur
`ON CONFLICT (domain,date) DO UPDATE` bei mehreren Läufen im selben Monat). Basis für die
Trendpanels „Referring Domains je Domain" / „Backlinks gesamt je Domain" im Deep-Dive-Dashboard
„DataForSEO & Sichtbarkeit". `competitor_id` ohne FK (Verlauf soll auch nach Löschen eines
Konkurrenten erhalten bleiben).

### `dataforseo_backlinks_lost` (Issue #209)
Grain: `(domain, domain_from)` — verlorene Backlinks je **eigener** Domain, DELETE+INSERT je
Domain/Lauf. Quelle: DataForSEO `backlinks/backlinks/live` mit `backlinks_status_type=lost` und
`mode=one_per_domain` (eine Zeile je verweisender Domain — für Outreach kontaktiert man die
Domain, nicht jede Seite), `pipelines/dataforseo/dataforseo_lost_backlinks.py`, **monatlicher**
Cron (1. des Monats 05:00). Felder gegen Testcall verifiziert (`example.de`, 2026-08-29):
`domain_from`, `url_from`, `url_to`, `anchor` (oft `null`), `dofollow`, `domain_from_rank`,
`backlink_spam_score`, `first_seen`, `last_seen`. Kosten $0,024 + $0,000036/Zeile.
**Reine Leseseite** (`/admin/dataforseo/lost`), noch **kein** Opportunity-Typ — die
Aufgaben-/Board-Anbindung folgt mit dem Linkaufbau-Board (Issue #225). Datenqualität bei
`demo` aktuell schwach: viele Spam-Verzeichnisse, `dofollow`/`domain_from_rank` allein
taugen nicht als Qualitätsfilter.

### `dataforseo_backlinks_lost_index` (Issue #209)
Grain: `(domain, date)` — append-only Monatsverlauf des Neu-/Verlust-Geschehens je eigener
Domain. Quelle: DataForSEO `backlinks/timeseries_new_lost_summary/live` (liefert **immer** die
volle Historie, `date_from` wird abgelehnt). Jeder Lauf upsertet alle zurückgelieferten
Monatszeilen per `ON CONFLICT (domain,date)` → die Trendlinie „Neue vs. verlorene
verweisende Domains je Monat" startet mit Verlauf. Spalten: `new_referring_domains`,
`lost_referring_domains`, `new_backlinks`, `lost_backlinks`.

### `dataforseo_keyword_ideas` (Issue #210)
Grain: `(sales_channel, keyword)` — Keyword-Ideen für **neue Inhalte**, für die die eigene Domain
aktuell nicht rankt (Content-Discovery jenseits von `dataforseo_keywords`/`dataforseo_keyword_gaps`).
Monatlicher Snapshot, DELETE+INSERT je `sales_channel`/Lauf, `pipelines/dataforseo/dataforseo_keyword_ideas.py`
(Cron 1. des Monats 06:00). Seeds kombiniert: Top-Keywords je Markt aus `dataforseo_keywords` +
kuratierte Begriffe aus `cf_term_context` (#52). Zwei DataForSEO-Labs-Endpunkte:
`keyword_ideas/live` mit `closely_variants=true` (Multi-Seed in **einem** Call je Seed-Pool,
`idea_method='closely_variants'`, kein `seed_keyword`) und `related_keywords/live` `depth=2`
(**ein Call je Seed**, `idea_method='related'`, mit `seed_keyword` + `depth`). `seed_source`
unterscheidet den Seed-Pool (`top_keyword` | `term_context`). Bei Kollision derselben Idee behält
die Pipeline **eine** Zeile (Priorität: `related` > `closely_variants`, dann `top_keyword` >
`term_context`, dann höheres `search_volume`). Kosten ~$0,0156/Call → bei Default
(`keyword_ideas_limit=20` + kuratierte Begriffe) ~$1,4/Monat für alle 4 Domains. Die rohe
`keyword_ideas`-API **ohne** `closely_variants` ist für einen Nischen-Shop unbrauchbar (liefert
themenfremde High-Volume-Keywords). **Reine Leseseite**
(`/admin/dataforseo/ideas`), **kein** Opportunity-Typ, **keine** Aufgaben-Erzeugung.
`keyword_difficulty` 0 = „unbekannt", nicht „trivial".

### `google_ads_campaign_geo` (Issue #162)
Grain: `campaign_id` (PRIMARY KEY) — aufgelöste Kampagne→Markt-Zuordnung, einmal je Lauf
komplett neu geschrieben (Upsert, kein Verlauf). Quelle: GAQL `campaign_criterion WHERE
campaign_criterion.type = 'LOCATION'` gegen die Google Ads API (`google-ads==32.0.0`,
mindestens API-Version v22 — v17–v21 sind gesunsettet und liefern pauschal `404`), `pipelines/google_ads/google_ads_campaigns.py`, **wöchentlicher**
Cron (So. 08:00). `geo_target_ids` hält die rohen `geoTargetConstant`-IDs (öffentlich stabil:
`2276`=DE, `2040`=AT, `2756`=CH). `sales_channel` = `de`/`at`/`ch` bei genau **einem**
passenden Geo-Target, sonst `all` (mehrere oder keine der drei Ziele) — Märkte werden bewusst
über die Standortausrichtung jeder Kampagne getrennt, nicht über ein Konto-übergreifendes
Feld (mit Christian abgestimmt 2026-08-30). Im echten Kaiguru-Konto zielt aktuell **jede**
Kampagne (aktiv/pausiert/entfernt) ausschließlich auf DE — der `all`-Zweig ist reiner Vorgriff
auf künftige AT/CH-Kampagnen, im Bestand noch nie erreicht.

### `google_ads_campaigns` (Issue #162)
Grain: `(sales_channel, campaign_id, date)` — tägliche Kampagnen-Performance, rollierendes
90-Tage-Fenster (Google backfillt Conversions bis zu ~7 Tage rückwirkend, daher `ON CONFLICT
DO UPDATE` statt DELETE+INSERT wie bei den monatlichen DataForSEO-Backlink-Tabellen).
`sales_channel` kommt aus `google_ads_campaign_geo`, wird hier nicht redundant aufgelöst.
`cost` = `metrics.cost_micros / 1e6` (Kontowährung, hier EUR). CPA/ROAS sind **keine**
gespeicherten Spalten — cf-review (`db.py::list_google_ads_campaigns`) berechnet sie aus
`cost`/`conversions`/`conversions_value` bei jedem Seitenaufruf (Division nur bei
Conversions/Kosten > 0, sonst `NULL`, kein Divide-by-Zero).

### `google_ads_keywords` (Issue #162)
Grain: `(sales_channel, campaign_id, ad_group_id, criterion_id, date)` — tägliche
Keyword-Performance je Ad-Group-Kriterium, gleiches rollierendes 90-Tage-Fenster wie
`google_ads_campaigns`, gleicher `ON CONFLICT DO UPDATE`. Quelle: GAQL `keyword_view`,
`pipelines/google_ads/google_ads_keywords.py`, läuft 20 Minuten NACH `google_ads_campaigns.py`
(So. 08:20) — liest die `sales_channel`-Zuordnung aus der bereits befüllten
`google_ads_campaign_geo`. `quality_score` kann `NULL` sein (Google liefert ihn nicht immer;
ein zurückgegebener Wert `0` wird als „unbekannt" behandelt und ebenfalls als `NULL`
gespeichert, nicht als echte 0). `keyword_text` ist der Join-Schlüssel zur View unten
(case-insensitive).

### `google_ads_paid_organic_overlap` (View, Issue #162)
Kein eigener Grain — je `(sales_channel, keyword_text)` werden die bezahlten Kosten/Klicks der
letzten **30 Tage** (fest im View-SQL, unabhängig vom in cf-review wählbaren Tages-Fenster für
die restlichen Kennzahlen) gegen die aktuellste organische Position aus `dataforseo_keywords`
gejoint (case-insensitive `lower(keyword)`-Vergleich). `signal`: `ranke_organisch_gut`
(organische Position ≤5 — möglicher Budget-Kandidat, Paid läuft ggf. neben einer bereits
starken organischen Platzierung), `organische_luecke` (keine Platzierung oder Position >20 —
Paid kompensiert eine echte organische Schwäche), `grenzbereich` (Position 6–20) dazwischen.
`organic_position`/`organic_url` sind `NULL`, wenn das Keyword aktuell nicht in
`dataforseo_keywords` getrackt wird. Reines Lese-Signal (cf-review `/admin/google-ads/overlap`
+ Deep-Dive-Dashboard „Google Ads"), noch keine Aufgaben-/Opportunity-Erzeugung — Konsum in
einem Priorisierungs-Score ist für #165 vorgesehen.

### `cf_competitor_urls` (Management-Layer, cf-review)
Grain: `(tenant, cms_type, cms_id, url, sales_channel)` — vom Nutzer pro Produkt/Kategorie
gepflegte kuratierte Konkurrenz-URLs (editierbar auf der Produkt-/Kategorie-Detailseite in
cf-review), NICHT zu verwechseln mit `dataforseo_competitor_sources`/`dataforseo_competitor_keywords`
(das sind reine Domain-Ebene-Pipeline-Tabellen ohne Produktbezug). `agents/agent2/db.py::get_competitor_urls()`
liest diese Tabelle; ihre Treffer bekommen in `_enrich_with_competitors()`
(`agents/agent2/main.py`) die höchste Priorität (`bestätigt` wenn aktuell auch in der Live-SERP,
sonst `kuratiert`). Seit 2026-07-15 (breitere Konkurrenz-Erkennung): geprüft werden nicht nur
das Primär-Keyword, sondern bis zu 3 weitere Longtail-/Striking-Distance-Keywords zusätzlich
gegen die Live-SERP, und kuratierte Domains ohne aktuellen SERP-Treffer werden zusätzlich per
DataForSEO-Domain-Check (`dataforseo_labs/google/ranked_keywords/live`, domain-scoped, Issue #155)
auf Themenrelevanz geprüft (`dataforseo_domain_match`). `COMPETITOR_CRAWL_LIMIT=10` deckelt das tatsächliche Crawlen+Gap-Analyse
(teuer), kuratierte/bestätigte Konkurrenten werden davon unabhängig IMMER vollständig gecrawlt.
Die Anzeigeliste (`seo_research_data.competitors`, sichtbar in cf-review) ist unbegrenzt.

### `matomo_visits`
Grain: `(sales_channel, date)` — tägliche Besuchszahlen (Spalte heißt `sales_channel`, nicht
`site_id` — hier korrigiert, da beim Lesen für Issue #161 aufgefallen).

### `matomo_referrers`
Grain: `(sales_channel, date, referrer_type)` — Traffic-Quellen.

### `matomo_landingpages`
Grain: `(sales_channel, date, url)` — Einstiegsseiten.

### `matomo_ai_referrals` (Issue #138)
Grain: `(sales_channel, date, assistant_name)` — Menschen, die per Link aus einem KI-Assistenten
(ChatGPT/Copilot/Perplexity) kommen. Quelle: Matomo `Referrers.getAIAssistants`.

### `matomo_ai_agents_overview` (Issue #138)
Grain: `(sales_channel, date)` — Mensch- vs. KI-Agent-Vergleich (Visits/Actions/Bounce-Rate je
Seite). Quelle: Matomo `AIAgents.get`.

### `matomo_ai_chatbot_requests` (Issue #138)
Grain: `(sales_channel, date, chatbot_name, page_url)` — seitengenaue Zugriffe von
KI-Chatbots ohne JS-Ausführung (z. B. ChatGPT-Crawler). Quelle: Matomo
`BotTracking.getAIChatbotRequests`. Grundlage für die Begriffs-/Seiten-Priorisierung in Issue
#137. Nur ab 2026-08-04 befüllt (Matomo-Feature erst seit diesem Datum aktiv).

### `matomo_bot_tracking_overview` (Issue #188)
Grain: `(sales_channel, date)` — tägliches Aggregat zu KI-Chatbot-Zugriffen (Requests,
akquirierte Besuche, 404s, Server-Fehler, eindeutige Chatbots, CTR). Quelle: Matomo
`BotTracking.get`. Setzt einen KORREKT funktionierenden `wsc_swplugin_datalayerga4matomo` voraus
(Fix 2026-09-12) — Daten vor diesem Datum sind durch den Bug
verzerrt/unvollständig.

### `matomo_ai_page_discrepancy` (Issue #188)
Grain: `(sales_channel, page_url, favoured_by)` — **kein Datum in der PK**, bewusste Abweichung
vom sonstigen Tages-Zeitreihen-Muster: `discrepancy_score` ist ein von Matomo über den
angefragten Zeitraum berechneter Wert (Rolling-90-Tage-Snapshot,
`period=range&date=last90`), auf Tagesbasis bei diesem Traffic-Volumen bedeutungslos. Jeder
Pipeline-Lauf überschreibt den Snapshot komplett, `computed_on` zeigt nur dessen Aktualität.
`favoured_by='human'`: Seiten mit hohem menschlichem Traffic, kaum KI-Zitierung (Quelle für
`opportunity_type='ai_visibility_gap'`). `favoured_by='ai'`: umgekehrt (KI zitiert mehr als
Menschen besuchen) — aktuell nur zur Beobachtung erfasst, kein eigener Opportunity-Typ. Quelle:
Matomo `BotTracking.getAIChatbotHumanFavouredPages`/`getAIChatbotAIFavouredPages`.

### `matomo_page_performance` (Issue #188)
Grain: `(sales_channel, date)` — site-weites tägliches Aggregat (`avg_page_load_time` u.a.).
Bewusst NICHT pro URL (Matomo `PagePerformance.get` liefert nur ein Aggregat pro Zeitraum; ein
Pro-URL-Ingest bräuchte einen eigenen `segment=pageUrl==...`-Call je bekannter URL — hunderte
zusätzliche API-Calls/Tag). Reicht für einen Trendverlauf, kein eigener Opportunity-Typ.

### `matomo_goals` (Issue #161)
Grain: `(sales_channel, date, goal_id)` — site-weite tägliche Goal-/Ecommerce-Übersicht. Quelle:
Matomo `Goals.get`, **ein Aufruf je Goal-ID mit explizitem `idGoal`**. Ursprüngliche Annahme war
ein einzelner Aufruf ohne `idGoal` mit Aufschlüsselung nach Goal-ID in der Antwort — live
widerlegt (2026-08-15): ohne `idGoal` liefert `Goals.get` nur die über ALLE Goals aggregierten
Zahlen, keine Aufschlüsselung. `goal_id` ist entweder die numerische Matomo-Goal-ID (als Text)
oder der reservierte Wert `ecommerceOrder`. Läuft unabhängig davon, ob überhaupt manuelle Goals
konfiguriert sind — Ecommerce-Daten sind auf allen 3 Demo-Sites bereits heute live (0
konfigurierte Goals zum Zeitpunkt der Implementierung, siehe Wiki `tools/matomo/matomo-goals` für die Einrichtung weiterer Goals).

### `matomo_page_conversions` (Issue #161)
Grain: `(sales_channel, url, date, goal_id)` — seitengenaue Conversion-/Umsatzzuordnung, bewusst
NUR für URLs aus `{tenant}_cf.content_optimizations` befüllt (kein Bulk-Pull wie
`matomo_page_metrics`). Grund: kein Matomo-Report liefert seitengenaue Goal-/Ecommerce-Daten als
Flat-Report (`Actions.getPageUrls`/`getEntryPageUrls` akzeptieren `idGoal` nicht, `API.getProcessedReport`
mit `idGoal` auf diesen Reports liefert einen echten Matomo-Fehler, live geprüft). Einziger
funktionierender Weg: `Goals.get` mit `idGoal` + `segment=entryPageUrl==<url>`, ein Aufruf je
(URL, Goal) — deshalb gezielt auf bereits optimierte URLs begrenzt (kostenbewusst, analog zum
DataForSEO-Muster). **Attributions-Caveat:** `entryPageUrl==X` rechnet
der GESAMTEN Visit-Conversion die Einstiegsseite zu (Session-Attribution, keine
Page-Kausalität) — dieselbe Attributions-Logik wie beim GSC-Positionsvergleich in
`optimization_impact`, kein neues Inkonsistenzproblem.

### `shopware_products`
Grain: `(sales_channel, product_id)` — Produktstammdaten je Sales-Channel.

### `shopware_pages`
Grain: `(sales_channel, url)` — indexierbare Produktseiten (Vater/Einzelartikel) mit aggregierten Bestelldaten.

### `shopware_page_briefing` (View)
Konsolidiert `shopware_pages` mit GSC-Daten, Crawl-Daten und Audit-Findings für das Agent-Briefing.

### `site_pages` (Issue #51, `meta_keywords`/`meta_description` seit Issue #150)
Grain: `(sales_channel, url)` — voller wöchentlicher Snapshot aller Sitemap-URLs je Sales-Channel (`pipelines/sitecrawl/sitecrawl.py`): Titel, `headings` (jsonb, alle H1–H6 als Liste), Wortanzahl, `meta_keywords`/`meta_description` (roher `<meta>`-Tag-Inhalt als Text, `NULL` falls das Tag fehlt). Kompletter Ersatz bei jedem Lauf (`write_disposition="replace"`), keine Historie. `meta_keywords` speist eine dritte Matching-Dimension in `agents/agent3/db.py::get_internal_link_candidates()` (ILIKE-Substring-Match gegen das Ziel-Keyword, neben Pfad-Nähe und Ankertext-Overlap) — `meta_description` wird aktuell nur miterfasst, noch ohne aktive Matching-Nutzung.

**Spalten aus dem Screaming-Frog-Export (Migration z13, Teil von #435/#168):** `status_code`, `indexable` (bool), `crawl_depth`, `unique_inlinks`, `h1`, jeden Sonntag mit dem Snapshot neu befüllt. `crawl_depth` ist `NULL` bei Seiten, die nur in der Sitemap stehen und im Crawl nirgends verlinkt sind (verwaist), das ist kein Fehler. Fällt der Crawl für einen Markt aus, bleiben seit Migration z21 die zuletzt bekannten Werte stehen (vorher waren alle Spalten dieses Marktes in dieser Woche `NULL`), der Grund steht in `site_crawl_runs`.

### `site_internal_links` (Issue #51)
Grain: keine Unique-Constraint (mehrere Links pro Quellseite) — interne ausgehende Links (`source_url` → `target_url`, `anchor_text`) je Sales-Channel, gleicher Snapshot-Lauf wie `site_pages`. Grundlage für Orphan-Page-Erkennung in `pipelines/opportunity_detector` (`opportunity_type='orphan_page'`).

### `site_broken_external_links` (Issue #151 Teil 2)
Grain: keine Unique-Constraint (mehrere kaputte externe Links pro Quellseite möglich) — externe Links (`source_url` → `target_url`, `anchor_text`, `target_status`), die Screaming Frog beim letzten wöchentlichen Sitecrawl-Lauf als Linkziel gefunden hat (`is_internal=false`) und die `pipelines/sitecrawl/sitecrawl.py` selbst per eigenem, bounded HEAD-Request (`_check_external_link_statuses()`) mit einem Fehler abgerufen hat (`target_status >= 400` oder `null` bei Timeout/DNS-Fehler) — **nicht** LibreCrawl selbst (`crawlExternalLinks` bleibt bewusst `false`). Nur externe Ziele — interne kaputte Links sind bereits vollständig über `site_pages` als Whitelist abgedeckt (`agents/agent4/checks.py` Punkt 10), es gibt hier bewusst keine Dopplung. `write_disposition="replace"` pro Sales-Channel bei jedem Sitecrawl-Lauf. Grundlage für `opportunity_type='broken_link'` in `pipelines/opportunity_detector` sowie den WARN-Check in `agents/agent4/checks.py` Punkt 10c.

### `site_broken_external_link_history` (Issue #151 Teil 2)
Grain: `(sales_channel, date)` — täglicher Zähler-Schnappschuss von `site_broken_external_links`, analog `site_orphan_history` (Issue #116). Bewegt sich nur einmal pro Woche (Sitecrawl läuft wöchentlich), Grundlage für den Trend auf der Seite „Technisches SEO“.

### `site_sd_issues` (Migration z21, Crawl-Export)
Grain: eine Zeile je `(sales_channel, url, severity, validation_type, problem)` mit `occurrences` (Zahl der Knoten im JSON-LD der Seite, an denen die Meldung auftrat). Quelle sind die Bulk-Exporte `Structured Data:Validation Errors` und `Structured Data:Validation Warnings` des Screaming Frog (`pipelines/sitecrawl/sd_issues.py`), die der Roh-Export je Knoten und in zehn Spalten-Tripeln breit schreibt (rund 420 Zeilen je Produktseite, auf einem Markt über eine Million Zeilen). Gespeichert wird die verdichtete Form, geschätzt 20.000 bis 30.000 Zeilen je Markt. `severity` ist `Fehler` oder `Warnung` (deutsch vereinheitlicht, ein unbekannter Wert des Spiders bleibt unverändert und wird zuletzt sortiert). **Wird je Markt in einer Transaktion ersetzt, aber nur nach einem Spider-Lauf, der funktioniert hat** (`pipelines/sitecrawl/crawl_store.py`, `site_crawl_runs.last_status = 'ok'`). Ein fehlgeschlagener Lauf lässt die alten Zeilen stehen. Keine `tenant`-Spalte, kein Primärschlüssel, Index `(sales_channel, severity)`. Rechte: `grafana_read`, `dwh_reader`, `cf_review` (nur lesen). Anzeige: Symfony-App → Analyse → Strukturierte Daten (häufigste Meldungen) und der Download in Analyse → Crawl-Export.

### `site_crawl_runs` (Migration z21, Crawl-Export)
Grain: `sales_channel` (Primärschlüssel), eine Zeile je Markt mit dem Ergebnis des letzten Sitecrawls: `last_attempt_at`, `last_success_at` (bleibt bei einem Fehlschlag stehen), `last_status` (`ok`, `timeout`, `error`, `no_export`, `licence`, `no_sitemap`), `spider_seconds`, `pages`, `message` (Grund, `NULL` bei `ok`). Wird für **jeden** Markt bei jedem Lauf geschrieben, auch bei einem Fehlschlag. Grundlage für den roten Hinweis auf der Seite Crawl-Export. Gleiche Konvention wie die übrigen Crawl-Tabellen (keine `tenant`-Spalte, Rechte lesend für `grafana_read`, `dwh_reader`, `cf_review`).

**Zusätzlich in Migration z21:** `SELECT` für `cf_review` auf `site_pages`, `site_internal_links` und `site_broken_external_links`. Diese Tabellen entstanden vor den Standardrechten aus Migration 89, die App läuft in Produktion als `cf_review` und hätte dort „permission denied“ bekommen.

**Migration z22 (#505):** `SELECT` für `cf_review` auf allen Tabellen und Views der DWH-Schemas (alle Mandanten und die Vorlage). Nicht vergeben werden `shared.dataforseo_raw_responses`, `shared.platform_settings` und `shared.schema_migrations`.

**Nach einem fehlgeschlagenen Lauf behält `site_pages` die letzten bekannten Seitenfakten** (`status_code`, `indexable`, `crawl_depth`, `unique_inlinks`, `h1`, `page_type`, `sd_*`) statt sie auf `NULL` zu setzen: dlt ersetzt `site_pages` mit `replace` als Ganzes über alle Märkte, ohne den alten Stand wären sie für den ausgefallenen Markt leer (`crawl_store.load_existing_facts`, analog zu den Canonicals).

### `site_content_positions` (Issue #171, Migration z17)
Grain: `(sales_channel, url, viewport, element, measured_on)` — vertikale Position wichtiger Elemente auf der **gerenderten** Seite (`y_position`, CSS-Pixel von der Seitenoberkante), je Messtag eine Zeile pro URL, Viewport (`desktop` 1366×768, `mobile` 411×731) und Element (`h1`, `first_paragraph`, `price`, `buy_button`, `faq`, `listing`). Dazu `page_height` und `viewport_height` (Grenze der ersten Bildschirmseite). Befüllt monatlich (am 1., 18:00 UTC) von `pipelines/sitecrawl/content_hierarchy.py`: eine feste Stichprobe von je 10 indexierbaren URLs mit Status 200 je Markt und Seitentyp (Auswahl per `md5(url)`, bleibt stabil, solange die URL-Menge gleich bleibt), gemessen per Screaming Frog im Render-Modus mit Custom JavaScript (`getBoundingClientRect`).

**`y_position IS NULL` heißt „nicht sichtbar gefunden“**, nicht „nicht gemessen“: eine nicht gemessene URL (Spider-Fehler, Zeitüberschreitung) hat gar keine Zeilen, und liegen weniger als die Hälfte der Stichprobe eines Viewports vor, speichert der Job die vorhandenen Werte, beendet sich aber mit einem Fehler (`cf_cron_status`). Welche Elemente je Seitentyp erwartet werden, steht in `content_position.py` (`EXPECTED_ELEMENTS`). Die Selektoren gehören zum Theme des Mandanten. Keine `tenant`-Spalte (das Schema ist die Mandantengrenze), Rechte für `grafana_read`, `dwh_reader`, `cf_review` (nur lesen). Anzeige: Symfony-App → Analyse → Content-Hierarchie.

### `site_filter_url_history` (Issue #169)
Grain: `(sales_channel, date)` — täglicher Zähler-Schnappschuss (analog `site_orphan_history`), wie viele Query-Parameter-URLs ("?" im URL, Heuristik für Filter-/Facet-Seiten) sowohl im eigenen Sitecrawl-Snapshot (`sitecrawl_total`/`sitecrawl_filter_count`) als auch **unabhängig davon** in Googles bekannten/indexierten URLs (`gsc_total`/`gsc_filter_count`, aus `gsc_page_metrics`, 28-Tage-Fenster) auftauchen, plus deren Überlappung (`gsc_filter_also_crawled`). Kein eigener `opportunity_type` — reine Bestandsaufnahme, keine pro-URL-Aufgabe. Empirisch verifiziert: Shopwares Filter-Widget arbeitet rein per AJAX, `sitecrawl_filter_count` bleibt daher strukturell nahe 0 — die eigentlich interessante Zahl ist `gsc_filter_count`, da Google Parameter-URLs auch über einen anderen Weg als den eigenen Sitecrawl kennen könnte. Berechnet in `pipelines/opportunity_detector/opportunity_detector.py::record_filter_url_history()`.

---

## Management-Layer (`demo_cf`)

### `cf_tasks` — Zentrale Aufgabenverwaltung

**Grain:** Eine Zeile pro Locale — DE-Optimierung ≠ AT-Optimierung.

| Spalte | Typ | Beschreibung |
|--------|-----|--------------|
| id | bigserial PK | |
| tenant | text | Mandant (Standard: demo) |
| cms_type | text | `shopware_product` / `shopware_category` / `shopware_glossary` / `shopware_blog` / `sulu_page` / `sulu_blog` — Agent 5 schreibt alle Shopware-Typen zurück (Sulu folgt Phase 2, Issue #27). `shopware_glossary` (Issue #137-Folge) ist dieselbe Shopware-Category-Entity wie `shopware_category`, nur mit eigenem Agent-3-Prompt (erklärend statt verkaufend, siehe `glossary_task` in `prompt_texts`) |
| task_type | text | `product` / `category` / `seo_opportunity` / `blog` |
| url | text | Ziel-URL |
| cms_id | text | Shopware-UUID oder Sulu-Seiten-ID |
| locale | text | `de-DE` / `de-AT` / `de-CH` / `en-INT` |
| status | text | Status-Flow (s.u.) |
| priority | text | `high` / `medium` (default) / `low` |
| briefing_data | jsonb | Agent-1-Output: Live-Content + SEO-Kontext |
| seo_research_data | jsonb | Agent-2-Output: XOVI/GSC-Recherche |
| create_social_posts | bool | Agent 3 erstellt Social-Varianten wenn true |
| analyze_competitors | bool | Agent 2 prüft Live-SERP (Primär- + bis zu 3 weitere Keywords) und `cf_competitor_urls` gegeneinander, crawlt bis zu `COMPETITOR_CRAWL_LIMIT=10` Konkurrenten (kuratierte immer vollständig) wenn true — siehe `cf_competitor_urls` oben (Issue #35, erweitert 2026-07-15) |
| erlebniswelt | text | Zuletzt von Agent-5-discovery erkannte Erlebniswelt (Shopware cms-page Name) — wird an Agent 3 für erlebniswelt-spezifische `field_templates` durchgereicht (Issue #76) |
| target_erlebniswelt | text | Ziel-Erlebniswelt (Shopware `cms_page_id`) — gesetzt = Agent 2 routet nach `researching` auf `switching_erlebniswelt` statt `creating` (Issue #76) |
| custom_prompt | text | Menschliche Ergänzung → geht additiv in Agent |
| notes | text | Interne Notiz — **Agent sieht das nicht** |
| qa_notes | text | QA-Notizen von Agent 4 |
| opportunity_id | bigint FK | Verknüpfte Opportunity (optional) |
| created_by | text | Wer die Aufgabe angelegt hat |
| deleted_at | timestamptz | Soft-Delete: NULL = aktiv |

**Status-Flow:**
```
open → briefing → researching → [switching_erlebniswelt] → creating → qa → review → approved → published
                                                                                          ↓
                                                                         (Fehler: qa_failed / publish_failed)
```
`switching_erlebniswelt` wird nur durchlaufen wenn `target_erlebniswelt` gesetzt ist (Issue #76)
— Agent 5 wechselt dann `cmsPageId` (mit Backup, `content_backups.backup_reason='cms_page_switch'`)
und discovert automatisch neu für die neue Erlebniswelt, bevor Agent 3 startet. Ein
Fehlschlag in diesem Schritt landet wie alle anderen Agent-5-Fehler auf `publish_failed`.

### `cf_seo_opportunities` — SEO-Opportunities

**Grain:** `(url, keyword, opportunity_type, locale)` — UNIQUE.

| Spalte | Typ | Beschreibung |
|--------|-----|--------------|
| id | bigserial PK | |
| tenant | text | Mandant |
| locale | text | `de-DE` etc. |
| opportunity_type | text | Typ (s.u.) |
| url | text | Betroffene URL |
| keyword | text | Ziel-Keyword |
| avg_position | numeric | GSC-Durchschnittsposition |
| impressions | int | Impressionen |
| ctr | numeric | Click-Through-Rate |
| source_date | date | Datum der Quelldaten |
| optimization_goal | text | Optimierungsziel (Freitext) |
| status | text | `new` / `accepted` / `ignored` / `resolved` (Issue #380: vom Detektor geschlossen, Ursache verschwunden) |
| last_detected_at | timestamptz | Letzter Detektorlauf mit Fund (Issue #380) |
| resolved_at | timestamptz | Zeitpunkt des automatischen Schließens (Issue #380) |
| missed_runs | smallint | Neue Datenstände der Quelle in Folge ohne Fund; ab 2 → `resolved` (Issue #380) |
| checked_source_date | date | Datenstand der Quelle bei der letzten Prüfung; nur ein neuerer Stand zählt als weiterer Lauf (Issue #380, Quelle je Typ: `SOURCE_DATE_SQL` im Detektor) |
| priority | text | `high` / `medium` / `low` / NULL — nur `competitor_keyword_gap` setzt das (Issue #207), sonst NULL. Wird beim Annehmen in `cf_tasks.priority` vorbelegt. |
| priority_score | smallint | 0–100, einheitlicher Score über ALLE Opportunity-Typen (Issue #165) — ergänzt `priority`, ersetzt es nicht (s.u. "Priority-Score-Formel"). |
| task_id | bigint FK | Verknüpfte Aufgabe (sobald angenommen) |

**Opportunity-Typen:**
- `striking_distance` — Seite auf Position 5–20, nahes Top-3-Potenzial
- `ctr_leak` — hohe Impressionen, niedrige CTR
- `cannibalization` — mehrere URLs ranken für dasselbe Keyword
- `new_content` — Keyword ohne passende Seite
- `blog_decline` — Matomo: Besuchsrückgang >30% über 60 Tage
- `blog_outdated` — letztes Sulu-Edit >6 Monate
- `orphan_page` (Issue #51) — Seite aus dem Sitecrawl-Snapshot ohne eingehenden internen Link
- `informational_gap` (Issue #53) — GSC-Suchanfrage mit Frage-Muster, rankende URL ist kein Blogartikel
- `broken_link` (Issue #151) — externer Link, der beim letzten Sitecrawl einen Fehler lieferte
- `ai_citation_gap` (Issue #192) — Konkurrent wird in KI-Antworten zitiert, eigene Domain nicht
- `competitor_keyword_gap` (Issue #207) — Konkurrent rankt (Top-20) für ein Keyword mit ≥100 Suchvolumen, eigene Domain nie (s.u.)
- `ai_visibility_gap` (Issue #188) — Seite mit hohem menschlichem Traffic, die KI-Chatbots laut Matomo BotTracking kaum/nie zitieren (Rolling-90-Tage-Snapshot aus `matomo_ai_page_discrepancy`, Schwellenwerte vorläufig)

**Priority-Score-Formel (Issue #165):**

`priority_score = impact (0–60) + severity (0–40) + kd_bonus (0–10, additiv, gedeckelt auf 100)` —
berechnet direkt in `pipelines/opportunity_detector/opportunity_detector.py`, in jedem `detect_*()`
selbst (nicht aus den generischen gespeicherten Spalten zurückgerechnet, da jeder Detektor die
nötigen Rohwerte bereits lokal vorliegen hat, bevor das Zeilen-Tupel gebaut wird). Ergänzt die
bereits bestehende qualitative `priority`-Spalte (high/medium/low), ersetzt sie nicht.

- **impact (0–60, `IMPACT_MAX`)**: log-skalierte Volumengröße je Typ
  (`_impact(value, cap) = round(min(1, log10(1+value) / log10(1+cap)) * 60)`) — log-skaliert,
  damit ein einzelner Ausreißer (z. B. eine Startseite mit 50.000 Impressionen) nicht alle
  anderen Zeilen desselben Typs auf nahe 0 staucht. `cap` ist der Wert, ab dem der Typ die volle
  Punktzahl erreicht (`IMPACT_CAP`-Dict im Code):

  | Typ | Volumensignal | Cap |
  |-----|----------------|-----|
  | striking_distance | impressions | 2000 |
  | ctr_leak | impressions | 2000 |
  | cannibalization | impressions | 1000 |
  | blog_decline | visits_older (Matomo-Baseline vor dem Rückgang) | 500 |
  | informational_gap | impressions | 1000 |
  | orphan_page | GSC-impressions der letzten 28 Tage (0 für eine wirklich unsichtbare Waisenseite) | 500 |
  | broken_link | kein Volumensignal — fixer Impact-Sockelwert `IMPACT_MAX * 0.5` (30) statt `_impact()` | — |
  | ai_citation_gap | search_volume | 1000 |
  | competitor_keyword_gap | search_volume | 1000 |
  | ai_visibility_gap | unique_human_pageviews | 500 |

- **severity (0–40, `SEVERITY_MAX`)**: typ-spezifisches "wie schlimm/wie nah dran"-Signal.

  | Typ | Severity-Signal |
  |-----|-----------------|
  | striking_distance | Positionsnähe zu Top-3 |
  | ctr_leak | CTR-Lücke zur erwarteten CTR bei dieser Position |
  | cannibalization | Anzahl konkurrierender URLs, gedeckelt bei 5 (bis 30 Punkte), plus bis 10 Punkte aus dem Crawl: 6 bei Seitentyp-Konflikt (z. B. Kategorie gegen Produkt), 4 bei Klicktiefe der Top-URL ab 4 |
  | blog_decline | Rückgangsstärke, gedeckelt bei 60 % (ein 90 %-Einbruch ist nicht dringlicher als ein 60 %-Einbruch) |
  | informational_gap | kein eigenes Signal über den Impact hinaus — fixer Sockelwert `SEVERITY_MAX * 0.5` |
  | orphan_page | kein eigenes Signal über den Impact hinaus — fixer Sockelwert `SEVERITY_MAX * 0.5` |
  | broken_link | `SEVERITY_MAX` bei komplett unerreichbarer Zielseite (Timeout/DNS), sonst `SEVERITY_MAX * 0.75` bei regulärem HTTP-Fehlercode |
  | ai_citation_gap | Anzahl zitierender Konkurrenten, gedeckelt bei 3 |
  | competitor_keyword_gap | aus der bestehenden `priority`-Einstufung: high → `SEVERITY_MAX`, medium → `SEVERITY_MAX * 0.6`, low → `SEVERITY_MAX * 0.25` |
  | ai_visibility_gap | Matomos eigener 0–100-`discrepancy_score`, linear auf 0–40 skaliert |

- **kd_bonus (0–10, `KD_BONUS_MAX`, additiv)**: nur bei Typen mit echtem Ziel-Keyword UND
  bekannter DataForSEO `keyword_difficulty` (`striking_distance`, `ctr_leak`,
  `informational_gap`, `ai_citation_gap`, `competitor_keyword_gap`) — leichteres Keyword
  (niedrige Difficulty) ergibt einen größeren Bonus (`round((100 - kd) / 100 * 10)`). Bei
  DataForSEO bedeutet `keyword_difficulty = 0` "unbekannt", nicht "trivial" — solche Zeilen werden beim Laden der Keyword-Difficulty
  (`load_keyword_difficulty()`, einmal pro Lauf, nicht pro Opportunity-Zeile) bereits
  ausgefiltert. Live nur bei ~6 % der `dataforseo_keywords`-Zeilen eine echte Difficulty bekannt
  — deshalb bewusst additiver Bonus statt Hauptfaktor, No-Op für die große Mehrheit der Zeilen.

  `own_visibility_index` (Issue #154) ist bewusst **nicht** eingebaut: es ist ein Channel-weiter
  Tages-/Wochen-Schnappschuss, kein Pro-URL-Signal — würde die Formel unsauber koppeln. Das
  Issue erlaubt das nur "sobald verfügbar" als spätere Ergänzung, keine Pflicht.

### `cf_locale_map` — Locale-Mapping

| locale | sw_language_id | sulu_locale | label |
|--------|----------------|-------------|-------|
| de-DE | 2fbb5fe2... | de | Deutsch (Deutschland) |
| de-AT | NULL* | de_AT | Deutsch (Österreich) |
| de-CH | NULL* | de_CH | Deutsch (Schweiz) |
| en-INT | NULL* | en | English (International) |

*AT/CH/INT UUIDs nach erster Shopware-API-Abfrage (`/api/language`) befüllen.

### `content_drafts` — Content-Entwürfe (Agent 3)

**Grain:** Eine Zeile pro Task + Content-Typ (social-Varianten als Kinder via `parent_draft_id`).

Wichtige Felder: `task_id`, `locale`, `content_type`, `status`, `meta_title`, `meta_description`, `h1`, `body`, `extra` (JSONB für typ-spezifische Felder), `deleted_at`.

### `content_backups` — Backup vor jedem Schreibvorgang (Agent 5)

Jeder Agent-5-Schreibvorgang speichert den **vollständigen aktuellen Inhalt** (alle `translated.*`-Felder) bevor er überschreibt. `restored_at` wird gesetzt wenn ein Rollback ausgeführt wurde.

`backup_reason` unterscheidet den Anlass: Default `pre_write` (normaler Content-Schreibvorgang,
`backup_data` enthält `translated.*`-Felder + `customFields`). `cms_page_switch` (Issue #76):
Erlebniswelt-Wechsel, `backup_data` enthält NUR `{"cmsPageId": "..."}` — ein Restore auf so einen
Backup setzt ausschließlich `cmsPageId` zurück, nicht die Content-Felder (siehe
`agents/agent5/main.py::_restore()`, verzweigt auf `backup_reason`).

### `content_optimizations` — Impact-Tracking-Anker

Wird bei `status = published` geschrieben. Enthält GSC-Werte **zum Zeitpunkt der Optimierung** (`position_before`, `ctr_before`, `impressions_before`) — Basis für den Vorher/Nachher-Vergleich auf der Seite „Wirkung“ (Issue #23).

### `optimization_impact` — View: GSC Vorher/Nachher (Issue #23)

Joint `content_optimizations` mit `demo.gsc_page_metrics` und liefert je Optimierung **eine Zeile pro Fenstergröße** (30/60/90 Tage, Long-Format — beim Lesen nach `window_days` filtern). `after_window_complete` ist erst `true`, wenn Fensterende + 3 Tage GSC-Meldeverzug in der Vergangenheit liegen; davor sind die `_after`-Werte unvollständig und werden ignoriert (auch von `pipelines/impact_calculator`).

**Vorzeichen-Konvention der Delta-Spalten** (überall gilt: positiv = Verbesserung):
- `position_improvement = position_before − position_after` (niedrigere Position ist besser, daher **nicht** `after − before`)
- `ctr_delta_pct_points = ctr_after − ctr_before` (Prozentpunkte)
- `impressions_delta_pct` / `clicks_delta_pct` = relative Veränderung in %

**Bewusster Unterschied zu `content_optimizations.position_before`:** Dort steht ein ungewichteter 30-Tage-Snapshot zum Publish-Zeitpunkt (`agents/agent5/db.py::get_gsc_snapshot`). Die View berechnet stattdessen einen impressions-gewichteten Schnitt über ein exaktes N-Tage-Fenster direkt vor `optimized_at`. Beide Werte müssen daher nicht exakt übereinstimmen — kein Bug, unterschiedliche Berechnungsmethode für unterschiedliche Zwecke (Live-Marker beim Schreiben vs. rückwirkende Fensteranalyse).

`cf_tasks.impact_summary` (Text) wird periodisch von `pipelines/impact_calculator` aus dieser View befüllt — angezeigt auf der App-Seite „Wirkung“.

**Conversions/Umsatz (Migration 63, Issue #161):** zwei weitere `LEFT JOIN LATERAL`-Blöcke gegen
`demo.matomo_page_conversions`, gleiche Vorher/Nachher-Fensterlogik wie die
GSC-Spalten. Neue Spalten: `conversions_before/after`, `conversions_delta_pct`,
`revenue_before/after`, `revenue_delta_pct` (Vorzeichen-Konvention identisch: positiv =
Verbesserung). `NULL` (nicht `0`), solange `matomo_page_conversions` für diese URL/dieses
Fenster keine Zeile hat — z. B. weil noch kein Goal konfiguriert war oder die URL erst kürzlich
optimiert wurde.

### `field_templates` — Feld-Registry

Definiert welche Felder Agent 3 erzeugt und Agent 5 zurückschreibt, je `content_type` und `erlebniswelt` (Shopware-CMS-Page-Name). Enthält Anweisungen, Format-Constraints und das Shopware-Zielfeld.

**Bugfix Issue #76:** Bis dahin rief `agents/agent3/main.py` `get_field_templates()` immer OHNE
`erlebniswelt` auf (Default `''`) — Discovery (Issue #44) hat zwar erlebniswelt-spezifische
Zeilen angelegt, Agent 3 hat sie aber nie genutzt. Seit #76 liest Agent 3 `cf_tasks.erlebniswelt`
und reicht es durch; Discovery (manuell + automatisch bei `researching`) schreibt diese Spalte.

### `field_blocklist` — Globale Sperrliste

Felder die **nie** von einem Agenten angefasst werden dürfen (GPSR, Canonical, Pickware, etc.).

### `market_profiles` — Markt-Zusatzprompt

Marktspezifische Prompt-Ergänzungen und Glossare (z.B. österreichische Schreibweisen, Schweizer CHF-Hinweis).

### `cf_term_context` — Begriffs-Kontext (Issue #52, #137)

Disambiguierung mehrdeutiger Fachbegriffe (z.B. "Stahlhaut" = Material vs. Anatomie) + kuratierte Referenzquelle. Marktunabhängig (Gegenstück zu `market_profiles.glossary`, das pro Locale gilt). Agent 2 gleicht Primär-Keyword/Longtail-Cluster per ILIKE-Substring gegen `term` **oder `synonyms`** ab, Treffer landen in `seo_research_data.term_context`. Agent 3 bekommt sie als Disambiguierungs-Hinweis im Prompt (`{{term_context}}`). Agent 4 warnt (WARN, kein FAIL), wenn der Begriff trotz vorhandenem Kontext nicht im Content vorkommt.

`synonyms` (Migration 52, `text[]`) deckt alternative Schreibweisen/regionale Varianten desselben Begriffs ab, die dieselbe kuratierte Zeile triggern sollen (Beispiel: "Wohnmotorwagen" ist die CH-amtliche Bezeichnung für "Wohnmobil" — ohne `synonyms` hätte ein Schweizer Task mit diesem Keyword nie gematcht). Eine Pflegestelle statt doppelter Kuration über mehrere Zeilen. Agent 3 nennt vorhandene Synonyme im `{{term_context}}`-Block als zusätzlichen Hinweis.

**Mehrfachtreffer sind gewollt, kein Bug:** Der ILIKE-Substring-Match kann pro Aufgabe mehrere Zeilen gleichzeitig treffen (z.B. matcht das Keyword "Anilinstahl" sowohl den spezifischen Begriff "Anilinstahl" als auch den generischen Begriff "Stahl", weil "Stahl" ein Teilstring von "Anilinstahl" ist). Das ist beabsichtigt — mehr passender Kontext schadet dem Modell nicht, ein Unterdrückungs-Mechanismus ("spezifischster Treffer gewinnt") wurde bewusst nicht gebaut, da bei der aktuellen Begriffsanzahl kein echtes Redundanzproblem besteht.

`context` und `facts` sind bewusst getrennte Felder (Nutzer-Feedback 2026-08-08): `context` ist eine **Anweisung** an die KI (in welchem Sinn der Begriff zu verwenden ist), `facts` eine **sachliche Referenz** (z.B. Wikipedia-Zusammenfassung). Diese Trennung spiegelt sich in der FAKTENTREUE-Regel von `house_style` — `facts` ist dort seit Migration 48 als vierte gleichwertig autorisierte Faktenquelle explizit genannt (neben geliefertem Content, Produktname, `custom_prompt`), sonst würde das Modell darin enthaltene Fakten trotz Vorhandensein hedgen/ignorieren (gleiches Muster wie bei `custom_prompt`, Migration 44).

`glossary_urls` (Migration 51, ersetzt das einspaltige `glossary_url` aus Migration 50) speichert die URL der eigenen Glossar-Seite eines Begriffs **pro Locale** als JSONB-Map (`{"de-DE": "...", "de-AT": "...", "de-CH": "...", "en-INT": "..."}`) — example.de/.at/.ch und example.com haben jeweils eigene Domains/URLs für denselben Begriff, ein einzelnes Textfeld konnte das nicht abbilden. `cf_term_context` selbst bleibt marktunabhängig (eine Zeile pro Begriff), nur diese eine Spalte variiert pro Locale — analog zum Muster in `market_profiles.glossary`. Rein manuell gepflegt, wird von keinem Agenten gelesen.

**`glossary_urls` muss NICHT auf eine eigene `shopware_glossary`-Seite zeigen** — jede bereits bestehende, thematisch passende Seite eignet sich (z.B. `/k/stahlarten/anilinstahl` oder `/k/einsatzbereiche/stahl-fuer-wohnbereich`, beides normale, verkaufsorientierte `shopware_category`-Seiten). Der Verkaufs-vs-erklärend-Unterschied betrifft nur, wie Agent 3 NEUEN Content für eine Seite schreibt — er hat keinen Einfluss darauf, wohin `glossary_urls` verlinken darf. Eine eigene `shopware_glossary`-Seite lohnt sich nur für Begriffe ohne natürliche bestehende Seite (z.B. generische Materialbegriffe wie "Stahl"/"Stahlhaut").

**JSON-LD `DefinedTerm` — seit 2026-08-09 fertig verdrahtet (Migration 53, PR #145):** Der Nutzer hat im Shopware-Plugin `wsc_swplugin_aiseotools` (außerhalb dieses Repos) selbst ein Custom Field `wsc_ai_seo_geo_defined_terms` (Textarea, String) in der Erlebniswelt "PL - Glossar - 2025" angelegt — dadurch von Agent 5s Discovery automatisch wie jedes andere Feld erkannt (`field_key=cf_geo_defined_terms`, `field_templates.id=2151`), kein Plugin-seitiger Code in diesem Repo nötig. `field_templates.store_as='defined_terms_json'` ist ein neuer reservierter Wert (analog `store_as='keywords'`, Migration 53 erweitert den `field_templates_store_as_check`-Constraint): `agents/agent3/prompts.py::split_main_output()` überspringt bei diesem Wert den LLM-generierten Text komplett und ruft stattdessen `_build_defined_terms_json()` auf, das **deterministisch** (kein LLM) aus `wikidata_id`→`https://www.wikidata.org/wiki/{id}`, `wikipedia_url`, `gnd_id`→`https://d-nb.info/gnd/{id}` und `glossary_urls[locale]` ein JSON-Array von `schema.org/DefinedTerm`-Objekten baut (gleiche Philosophie wie `_derive_keywords()` — exakte URLs/IDs werden im Code erzwungen, nicht dem Modell anvertraut). Landet wie `store_as='extra'` in `content_drafts.extra[field_key]` — `store_as` ist hier nur ein Dispatch-Signal für Agent 3, keine eigene Spalte (Agent 5s `_draft_value()` behandelt beide Werte identisch). Enthält bewusst **kein** `inDefinedTermSet` (optional in schema.org, keine erfundene Glossar-Übersichtsseite verlinken). Begriffe ohne `wikidata_id` werden übersprungen (kein leerer/kaputter JSON-LD-Eintrag), leere Trefferliste ergibt `""` (Feld bleibt leer, kein `<script>`-Tag). Das Twig-Rendering (`{{ ...customFields.wsc_ai_seo_geo_defined_terms|raw }}`) im Theme liegt in der Verantwortung des Nutzers, nicht dieses Repos.

Seit Issue #137 zusätzlich `wikidata_id` (Q-ID), `wikidata_label` (deutsches Klartext-Label, wird beim Verifizieren mitgespeichert), `gnd_id` + `wikipedia_url` (seit Migration z16, Issue #167, zusätzlich `wikidata_label_en` und `wikipedia_url_en` für die englische Seite) — maschinenlesbare Entitäts-Zuordnung für das obige `DefinedTerm`+`sameAs`. Alle diese Spalten werden ausschließlich manuell befüllt (Wikidata-Suchtreffer immer von Hand gegen die volle Entitätsseite verifizieren, bevor die Q-ID gespeichert wird — eine falsche Zuordnung ist schädlicher als gar keine). Agent 2 liest `wikidata_id`/`wikidata_label`/`facts`/`gnd_id`/`wikipedia_url`/`glossary_urls` mit, Agent 3 wählt Label und Wikipedia-Link nach der Locale der Aufgabe (en-INT zuerst englisch, sonst zuerst deutsch, fehlt ein Wert, gilt der andere; `_wikidata_names()` in `prompts.py`) und hängt das Label (falls vorhanden) als zusätzlichen, von Menschen bestätigten Disambiguierungs-Anker an den `{{term_context}}`-Block an, plus `facts` als eigene "Faktenquelle"-Zeile (kein Live-API-Call zur Laufzeit — die nackte Q-ID allein wäre für das Modell bedeutungslos, daher das gecachte Label). Der Bestätigungsschritt im Web-UI zeigt zusätzlich die Wikipedia-Zusammenfassung (REST-Summary-API) an und übernimmt sie per `COALESCE` als `facts`-Vorschlag **nur wenn `facts` noch leer ist** — eine bereits von Hand kuratierte Faktenquelle wird nie überschrieben, danach jederzeit im UI editierbar.

### `prompt_texts` — DB-editierbare Prompts

`house_style`, `product_page_task`, `category_task`, `glossary_task`, `blog_task`, `market_derive_system` u.a. — werden zur Laufzeit aus der DB geladen, kein Deployment nötig für Prompt-Anpassungen. `glossary_task` (Issue #137-Folge) ist die Task-Instruktion für `cms_type=shopware_glossary`, nutzt aber bewusst `category_user` als User-Prompt-Vorlage (gleiches Feldschema wie `shopware_category`).

---

## Wichtige Regeln

1. **Locale-Strategie:** Eine `cf_tasks`-Zeile pro Locale — DE-Optimierung ≠ AT-Optimierung
2. **Backup zuerst:** Agent 5 schreibt immer zuerst in `content_backups`, dann erst in Shopware/Sulu
3. **Soft-Delete:** `deleted_at IS NOT NULL` = Papierkorb; automatische Bereinigung nach 30 Tagen (Ofelia 03:00)
4. **Null statt leer:** Shopware-Felder auf DE-Vererbung zurücksetzen = `null` patchen, **nicht** `""` schreiben
5. **AT/CH/INT UUIDs:** `cf_locale_map.sw_language_id` für AT/CH/INT noch leer — vor Agent-5-Einsatz befüllen

---

## Referenz

- `docs/shopware-inheritance.md` — Gemessene Shopware-Vererbungsregeln
- `core/init/` — Datenbank-Grundstand (Schema, Startdaten, Logins)
