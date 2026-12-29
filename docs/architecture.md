# Architektur

## Überblick

Datenpipelines füllen ein PostgreSQL-Data-Warehouse. Daraus erkennt das System Opportunities. In der
App nimmt ein Mensch sie als Aufgabe an, n8n startet nacheinander die Agenten, das Ergebnis wird
geprüft, freigegeben, ins CMS geschrieben und danach gemessen.

| Agent | Aufgabe |
|-------|---------|
| 1 | Live-URL crawlen und Briefing erstellen |
| 2 | Recherche zu Suchbegriffen und Konkurrenz |
| 3 | Inhalte und Social-Varianten erzeugen |
| 4 | Qualitätsprüfung |
| 5 | Ins CMS schreiben (mit Backup) |

## Mandanten

Ein Mandant steht für ein Konzept (gleiche Prompts, Hausstil, Glossar). Mehrere Domains desselben
Konzepts sind Märkte eines Mandanten. Jeder Mandant hat eigene PostgreSQL-Schemas, neue entstehen aus
der Vorlage `tenant_template`. Details: [`kaiguru/tenant-architecture.md`](kaiguru/tenant-architecture.md).

Phase und Entscheidungen: [`../Projekt.md`](../Projekt.md).
