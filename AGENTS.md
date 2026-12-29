# Regeln für KI-Agenten

@Projekt.md

Zuerst `README.md`, `Projekt.md` und `docs/architecture.md` lesen.

## Arbeitsweise

- Nie direkt auf `main` committen, immer `feature/...` oder `fix/...`.
- `.env`-Dateien nicht verändern, keine Zugangsdaten ins Repo.
- Datenbankänderungen richten sich nach der Projektphase in `Projekt.md`. Ausgeführt werden sie nur nach Bestätigung.
- Beispiele und Tests nutzen `example.com`, `192.0.2.x` und erfundene Namen.
- Funktionen und Klassen in eigene Module auslagern, keine langen Sammeldateien.

## Verbindliche Regeln

- Agent 5 schreibt erst, nachdem ein Snapshot in `content_backups` liegt.
- Shopware-Felder, die wieder die Basissprache zeigen sollen, werden mit `null` geschrieben, nie mit `""`.
  Gelesen wird `translated.<feld>`. Details: `docs/shopware-inheritance.md`.
- Opportunities und Aufgaben gibt es je Locale einzeln, nie aggregiert.
- Geschützte Felder (`field_templates.protected`) werden nie überschrieben.

## Status-Flow

```
open -> briefing -> researching -> [switching_erlebniswelt] -> creating -> qa -> review -> approved -> published
                                                                          (Fehler: qa_failed / publish_failed)
```

Ein Statuswechsel in der App ruft n8n auf, n8n startet den passenden Agenten.
