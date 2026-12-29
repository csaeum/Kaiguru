"""
Native Shopware-Felder je Entity -- EINE Quelle fuer Discovery und Backup (Issue #276 Punkt 12).

Vorher standen dieselben Feldnamen doppelt: `KNOWN_NATIVE`/`BLOG_NATIVE` in discovery.py (was
Agent 5 SCHREIBEN darf) und `BACKUP_NATIVE`/`BLOG_BACKUP_NATIVE` in shopware.py (was vorher
GESICHERT wird). Beide Listen waren deckungsgleich, aber durch nichts aneinander gebunden.

Warum das gefaehrlich ist: taucht ein neues natives Feld nur in der Discovery-Liste auf, wird es
ab dem naechsten Lauf beschrieben, ohne dass der alte Wert je im Backup landet -- ein
Schreibvorgang, der sich nicht mehr rueckgaengig machen laesst. Das verletzt die Projektregel
"jeder Schreibvorgang muss rueckgaengig machbar sein" lautlos, ohne Fehlermeldung. Genau dieses
Muster ist in docs/ schon zweimal dokumentiert (Discovery-Pfad != Write-Pfad,
"keywords" Issue #119 Punkt 15).

Die Backup-Listen werden deshalb aus diesen Definitionen ABGELEITET (`tuple(...)` ueber die
Schluessel) statt separat gepflegt. Ein neues Feld hier ergaenzt beide Seiten gleichzeitig.
"""

# native Shopware-Felder → (field_key, default active) fuer Produkt/Kategorie/Glossar.
# "keywords" (Issue #119 Punkt 15-Nachtrag, 2026-07-15): Product- UND Category-Entity haben
# ein echtes natives keywords-Feld (live gegen die Admin-API verifiziert, translated.keywords),
# das den <meta name="keywords">-Tag der Live-Seite speist -- bis dahin faelschlich als
# DRAFT_ONLY_KEYS gefuehrt, wodurch Agent 5 generierte Keywords NIE nach Shopware zurueckschrieb.
PRODUCT_NATIVE: dict[str, tuple[str, bool]] = {
    "metaTitle": ("meta_title", True),
    "metaDescription": ("meta_description", True),
    "description": ("body", True),
    # Issue #397: `name` ist der Artikel-/Kategoriename, KEIN SEO-Satz. Die generierte H1 darf ihn
    # nicht ueberschreiben (Farbe, Keyword-Zusaetze, Aenderung der Shop-Anzeige). Neue
    # Erlebniswelten bekommen das Feld deshalb deaktiviert; es bleibt im Backup und laesst sich
    # in den Einstellungen bewusst wieder einschalten.
    "name": ("h1", False),
    "keywords": ("keywords", True),
}

# native Felder fuer werkl_blog_entry (Issue #71) - "slug" bewusst NICHT gemappt: das ist die
# URL, automatisches Ueberschreiben durch Agent 5 wuerde bestehende Rankings/Backlinks brechen.
# "content" ist bei werkl_blog_entry IMMER null (live an 10 Artikeln gemessen) - der Artikeltext
# liegt komplett in den CMS-Page-Slots der zugewiesenen cmsPageId, siehe discovery.py editor_slot.
# ANDERE Feldnamen als bei Produkt/Kategorie (title/teaser statt name/description): ohne eigene
# Liste wuerde read_translated()/_restore() bei Blog-Tasks title/teaser NIE lesen oder
# zuruecksetzen (live entdeckt: ein Restore-Test liess Test-Werte in title/teaser stehen,
# obwohl metaTitle/metaDescription korrekt zurueckgesetzt wurden).
BLOG_NATIVE: dict[str, tuple[str, bool]] = {
    "metaTitle": ("meta_title", True),
    "metaDescription": ("meta_description", True),
    "title": ("h1", True),
    "teaser": ("short_text", True),
}

# Abgeleitet, nicht gepflegt: exakt die Felder, die Agent 5 schreiben darf, werden vorher
# gesichert. Die Reihenfolge weicht von der frueheren handgepflegten Liste ab -- sie ist
# funktional irrelevant, beide Werte werden nur per Schluessel bzw. Mitgliedschaft genutzt
# (read_translated(): Dict-Comprehension + "in"-Pruefung fuer _inherited).
BACKUP_NATIVE: tuple[str, ...] = tuple(PRODUCT_NATIVE)
BLOG_BACKUP_NATIVE: tuple[str, ...] = tuple(BLOG_NATIVE)

# cms_type → Feldnamen-Liste fuer Backup/Restore (read_translated() + main.py::_restore()).
BACKUP_NATIVE_MAP: dict[str, tuple[str, ...]] = {
    "shopware_product": BACKUP_NATIVE,
    "shopware_category": BACKUP_NATIVE,
    "shopware_glossary": BACKUP_NATIVE,
    "shopware_blog": BLOG_BACKUP_NATIVE,
}
