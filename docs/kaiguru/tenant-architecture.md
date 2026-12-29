# Mandanten-Architektur

## Schema pro Mandant

Jeder Mandant bekommt zwei PostgreSQL-Schemas in der Datenbank `seo_warehouse`:

| Schema | Inhalt |
|--------|--------|
| `<mandant>` | SEO-Data-Warehouse: Daten der Pipelines |
| `<mandant>_cf` | Management: Aufgaben, Entwürfe, Backups, Opportunities |

Gemeinsame Tabellen liegen im Schema `shared`, unter anderem die Registry `shared.tenants` und die
Zugangsdaten `shared.tenant_credentials`.

## Zugangsdaten

Zugangsdaten werden je Mandant und Dienst verschlüsselt in der Datenbank gespeichert (Fernet). Der
Schlüssel `TENANT_CREDENTIALS_ENCRYPTION_KEY` steht in der `.env`. Er darf nach dem ersten Setzen nicht
mehr geändert werden, sonst sind alle gespeicherten Zugangsdaten unlesbar.

## Neue Mandanten

Neue Mandanten werden aus den Vorlage-Schemas `tenant_template` und `tenant_template_cf` angelegt
(Struktur plus allgemeine Startdaten). Die Vorlage baut der Betreiber mit
`deploy/build-tenant-template.sh`. Die Schemas `demo` und `demo_cf` aus dem Grundstand sind nur die
Quelle dafür und werden auf einer neuen Installation mit `--drop-reference` entfernt.

Der Wizard der App (`TenantProvisioner`) geht so vor:

1. Name prüfen (`^[a-z_][a-z0-9_]*$`, nicht `tenant_template*`), mindestens ein Markt.
2. Struktur der Vorlage mit `pg_dump --schema-only` holen. `pg_dump` legt je Tabelle eigene Sequenzen an
   und übernimmt Fremdschlüssel, `CREATE TABLE ... LIKE` täte das nicht.
3. Schemanamen ersetzen, `ALTER DEFAULT PRIVILEGES` entfernen, Startdaten ohne Zählerspalten kopieren.
4. `shared.apply_template_default_acls()` ausführen, alles in einer Transaktion.

Die App läuft mit der eingeschränkten Rolle `cf_review`. Änderungen an diesem Ablauf brauchen einen
Test mit genau dieser Rolle.

## Migrationen

Gilt erst ab dem Live-Betrieb, siehe `Projekt.md`.

Mandantenbezogene Migrationen schreiben keinen Schemanamen fest. Sie laufen über
`shared.migration_targets()`, sonst erreichen sie neue Mandanten und die Vorlage nicht. Angewendete
Dateien stehen in `shared.schema_migrations`.
