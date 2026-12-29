# Mitmachen

Danke für dein Interesse an Kaiguru.

## Ablauf

1. Bei größeren Änderungen zuerst ein Issue anlegen und das Vorgehen abstimmen.
2. Repo forken, Branch `feature/...` oder `fix/...` anlegen.
3. Pull Request gegen `main` stellen. Commit-Messages auf Englisch nach Conventional Commits.

Die Entwicklung läuft auf einem eigenen Git-Server, GitHub ist dessen Spiegel. Angenommene Pull
Requests werden deshalb nicht auf GitHub gemergt, sondern vom Maintainer übernommen. Deine Commits
und dein Name bleiben dabei erhalten, der Pull Request wird danach geschlossen.

## Prüfungen

Die Befehle der CI stehen in `ci/*.sh` und lassen sich im Projekt-Root ausführen, zum Beispiel
`bash ci/python.sh black`.

## Code

- PHP: PSR-12, `strict_types`, PHPStan und PHP-CS-Fixer müssen grün sein.
- Python: `black`, `flake8` und `mypy` wie in der CI.
- Kommentare im Code auf Englisch.
- Keine Zugangsdaten, echten Domains oder Kundendaten. Beispiele nutzen `example.com` und `192.0.2.x`.
- Datenbankänderungen richten sich nach der Projektphase in [`Projekt.md`](Projekt.md): vor dem ersten Live direkt
  im Grundstand `core/init/001-003`, danach nur als neue Migration.

## Lizenz

Mit deinem Beitrag stellst du ihn unter die GNU AGPL v3 dieses Projekts.
