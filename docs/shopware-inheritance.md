# Shopware Felder-Vererbungslogik (Admin-API)

> **Gemessen** am 2026-06-26 in ContentFactory-Stack V1.
> Testwerkzeug: `Docker-Stacks/ContentFactory-Stack/shopware/test_inheritance.py`
> Vollständige Original-Doku: `Docker-Stacks/ContentFactory-Stack/docs/Felder-Vererbungslogik.md`
>
> **Diese Regeln nicht raten — sie sind empirisch verifiziert. Agent 5 muss sie exakt einhalten.**

---

## Grundprinzip

DE (`2fbb5fe2…`) ist die Standard-/Basissprache. Alle anderen Märkte (AT, CH, international)
**erben feld- und schlüsselgenau von DE**, solange sie selbst nichts gesetzt haben:

- Ein Feld, das **nicht geschrieben** wird → zeigt weiter DE (vererbt).
- Ein Feld, das **geschrieben** wird → entkoppelt automatisch nur dieses Feld.
- Das gilt nativ (`name`, `metaTitle`, `metaDescription`, `description`) **und** für jeden einzelnen `customField`-Schlüssel.

Die Shopware-API setzt die Translation-Struktur dahinter selbst. Vererbung muss **nicht** manuell verwaltet werden.

---

## Content korrekt lesen

`GET /api/product/{id}` mit Header `sw-language-id: <markt-uuid>`:

| Wert | Bedeutung |
|------|-----------|
| **Top-Level-Feld** (`metaDescription`, `customFields`) | Roher eigener Sprachwert. `null` = dieses Feld erbt. |
| **`translated.<feld>`** | Vererbungs-aufgelöster Wert = **was die Storefront zeigt**. |

**Wichtig:** Immer `translated.*` lesen, nie das rohe Top-Level-Feld auswerten. Rohe Felder zeigen bei erbenden Märkten `null`, auch wenn die Storefront den DE-Wert anzeigt.

Für Backups (in `content_backups`): `translated.*`-Werte speichern — das ist was der Besucher sieht.

---

## Gemessenes Verhalten

| Aktion (Markt CH) | Rohes Feld | Angezeigt (`translated`) | Folge |
|---|---|---|---|
| **Natives Feld schreiben** | wird gesetzt | eigener Wert | Nur **dieses** Feld entkoppelt; alle anderen Felder + customFields erben weiter DE |
| **customFields mit einem Key schreiben** (ohne Merge) | nur dieser Key | alle DE-Keys + überschriebener Key | customFields erben **pro Schlüssel**: ungeschriebene Keys zeigen weiter DE |
| **Natives Feld auf `null` patchen** | wird `null` | wieder DE | **Re-Kopplung**: Feld erbt wieder DE — wird nicht leer |
| **`customFields` auf `null` patchen** | `customFields = null` | wieder alle DE-Keys | Re-Kopplung des gesamten customFields-Blocks |

---

## Regeln für Agent 5

### 1. Nur locale-spezifische Felder schreiben

Wenn AT/CH optimiert wird: nur die Felder schreiben, die einen eigenen Wert brauchen.
Alles Ungeschriebene erbt DE automatisch — das ist das gewollte Verhalten.

```python
# Richtig: nur metaTitle hat AT-spezifischen Inhalt
payload = {"metaTitle": "Produkt kaufen in Österreich"}

# Falsch: leere Felder mitsenden entkoppelt sie mit leerem Inhalt
payload = {"metaTitle": "...", "metaDescription": "", "description": ""}
```

### 2. Zurück auf DE: `null`, nicht `""`

```python
# Richtig: Feld koppelt zurück an DE
payload = {"metaDescription": null}

# Falsch: leerer String entkoppelt mit leerem Inhalt — Storefront zeigt ""
payload = {"metaDescription": ""}
```

### 3. customFields: nur geänderte Keys schreiben

```python
# Richtig: nur den geänderten Key, fremde Keys erben weiter
payload = {"customFields": {"wsc_seo_description": "Neue Beschreibung"}}

# Unnötig aber unschädlich: vorher lesen + mergen
existing = get_custom_fields(product_id, locale)  # liest translated.customFields
payload = {"customFields": {**existing, "wsc_seo_description": "Neue Beschreibung"}}
```

**Geschützte Keys** (nie überschreiben) — gemessen gegen die echten custom-field-set-Definitionen (Issue #74):
`custom_produkte_wsc_gpsr_*`, `custom_produkte_wsc_seo_canonical_*`, `custom_produkte_wsc_zusatzfelder_stahlhautberechnung_*`, `wsc_ai_seo_canonical_*`

### 4. Backup vor dem Schreiben

```python
# Pflichtschritt vor JEDEM Schreiben
current = get_translated_fields(product_id, locale)  # translated.* lesen
save_to_content_backups(task_id, locale, cms_type, entity_id, current)
# Erst danach schreiben
write_to_shopware(product_id, locale, payload)
```

### 5. Impact-Marker nach dem Schreiben

```python
# Nach erfolgreichem Schreiben
gsc_position = get_current_gsc_position(url, locale)
save_to_content_optimizations(task_id, url, locale, gsc_position)
```

---

## API-Aufrufe

```python
# Lesen (locale-spezifisch)
GET /api/product/{id}
Headers: sw-language-id: <locale-uuid>, Accept: application/json

# Schreiben (locale-spezifisch)
PATCH /api/product/{id}
Headers: sw-language-id: <locale-uuid>, Content-Type: application/json
Body: {"metaTitle": "...", "customFields": {"key": "value"}}

# Re-koppeln (ein Feld zurück auf DE)
PATCH /api/product/{id}
Headers: sw-language-id: <locale-uuid>
Body: {"metaDescription": null}

# Re-koppeln (ganzen customFields-Block zurück auf DE)
PATCH /api/product/{id}
Headers: sw-language-id: <locale-uuid>
Body: {"customFields": null}
```

**Hinweis:** `DELETE` auf `product_translation` via `_action/sync` liefert 403 (fehlende Rechte).
Der `null`-PATCH ist der korrekte und unterstützte Weg zur Re-Kopplung.

---

## Locale → Shopware-Sprach-UUID

Die UUIDs sind instanz-spezifisch und müssen aus dem
jeweiligen Shopware-System gelesen werden:

```bash
GET /api/language?filter[locale.code]=de-DE
```

DE-UUID für Demo (gemessen 2026-06-26): `2fbb5fe2e29a4d70aa5854ce7ce3e20b`
AT/CH/INT: aus `cf_locale_map`-Tabelle lesen (wird in Issue #10 angelegt).

---

## Re-Kopplung über die API (Zusammenfassung)

| Ziel | Methode | Ergebnis |
|------|---------|---------|
| Ein Feld zurück auf DE | `PATCH` mit `{"feld": null}` | Feld erbt wieder DE |
| Ganzen customFields-Block zurück | `PATCH` mit `{"customFields": null}` | Alle Custom-Keys erben DE |
| Ganze Sprach-Translation löschen | `POST /_action/sync` (delete) | 403 — nicht verfügbar |

Nach einem `null`-PATCH kann eine all-null `product_translation`-Row in der DB verbleiben.
Das ist funktional harmlos — die Storefront zeigt korrekt DE-Werte.

---

## Backups muessen BEIDE Ebenen fuehren (Issue #273)

Ein Backup, das nur `translated.<feld>` sichert, verliert die Vererbungsinformation: Bei einem
erbenden AT/CH-Feld steht dort der aufgeloeste DE-Text, nicht `null`. Ein Restore aus einem
solchen Backup schreibt diesen Text als **eigenen, harten Marktwert** zurueck und kappt die
Vererbung dauerhaft — die Storefront sieht danach identisch aus, aber eine spaetere
DE-Aenderung schlaegt fuer diesen Markt nicht mehr durch.

`ShopwareReader.read_translated()` (agent5) vermerkt deshalb zusaetzlich unter `_inherited`,
welche nativen Felder zum Lesezeitpunkt geerbt haben (rohes Top-Level-Feld ist `null`). Beide
Ebenen stehen in derselben API-Antwort, ein zweiter Request ist nicht noetig.
`build_restore_payload()` patcht diese Felder beim Restore wieder auf `null`.

Live an echten Produktivdaten gemessen (2026-09-17, Produkt "ALCANTARA® Avant"):

| Sprache | `name` roh | `name` translated | `_inherited` |
|---------|------------|-------------------|--------------|
| de-DE | `ALCANTARA® Avant` | `ALCANTARA® Avant` | `[]` |
| de-AT | `None` | `ALCANTARA® Avant` | `['name']` |

Das AT-Produkt erbt `name`, hat aber eigene `metaTitle`/`metaDescription`/`keywords` — genau
die feld- und schluesselgenaue Vererbung aus Regel 1/2 oben.

**Wichtig:** Der Vererbungszustand laesst sich nachtraeglich NICHT rekonstruieren. Ein
AT-Text, der mit dem DE-Text identisch ist, kann geerbt oder bewusst gesetzt sein — nicht
unterscheidbar. Backups von vor #273 (`_inherited` fehlt) werden deshalb weiterhin hart
zurueckgeschrieben, mit einer Warnung im Log.

