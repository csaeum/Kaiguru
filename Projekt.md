# Projekt

Phase und Entscheidungen. Den Aufbau beschreibt [`docs/architecture.md`](docs/architecture.md).

## Projektphase: Aufbau (noch kein Live-System)

- Die Datenbank wird wie ein neues System behandelt. Änderungen gehen direkt in `core/init/001-003`.
- Keine Migrationen. Nach einer Schemaänderung wird die Datenbank neu aufgebaut.
- Vor dem ersten Live wird der Neuaufbau einmal im DDEV durchgespielt.

## Ab dem Live-Betrieb

Gilt, sobald das Live-System genutzt wird. Der Stichtag wird dann hier eingetragen.

- Der Grundstand ist eingefroren. Änderungen nur noch als Migration ab `004-`, von Tag zu Tag.
- Jede Migration wird mehrfach im DDEV durchgespielt: auf dem Stand des letzten Tags,
  mit Sicherung vorher und Schema-Vergleich gegen eine frische Installation.
- Vor dem Rollout wird sie bewertet: Risiko für Daten, Dauer, Rückweg.

## Entscheidungen

| Frage | Entscheidung | Grund |
|-------|--------------|-------|
| Oberfläche | Eigene Symfony-App | NocoDB sperrt Feldtypen bei externem PostgreSQL, Directus begrenzt die Nutzerzahl |
| Sprachen | Was ein Mensch anklickt ist PHP, Hintergrundarbeit Python | Gut lesbar und prüfbar |
| Datenbank | Eine PostgreSQL für alles, Schema aus SQL-Dateien | Kein Abgleich zwischen Systemen |
| Agenten-Start | HTTP-Aufruf an n8n beim Statuswechsel | Agenten laufen nur auf Benutzeraktion |
| Zugriff | Direkte Ports, kein Traefik | Einfacher Betrieb hinter Firewall oder Reverse-Proxy |
| Reporting | Seiten in der App, Alarme per n8n | Kein eigener Reporting-Dienst |
| Sicherung | Jeder Schreibvorgang ins CMS ist rückgängig machbar | `content_backups` |
| Datenbankrollen | App `cf_review`, Agenten `cf_app` | Nur die nötigen Rechte |
