# kaiguru-app

Neue Oberfläche von Kaiguru auf Basis von Symfony 7.4, PHP 8.4 und Tailwind. Sie löst
`review/cf-review/` schrittweise ab (Issue #337) und läuft bis dahin parallel.

## Lokal starten

```bash
cd review/kaiguru-app
ddev start
ddev composer install
ddev exec tools/schema_laden.sh
```

Danach erreichbar unter <https://kaiguru-app.ddev.site>. `ddev start` lädt Tailwind und baut das CSS.
Während der Arbeit an Templates: `ddev exec bin/console tailwind:build --watch`.

## Agenten starten

Statuswechsel gehen an n8n, wenn `N8N_WEBHOOK_URL` und `INTERNAL_AGENT_TOKEN` gesetzt sind. Ohne die URL
ändert die App nur den Status und zeigt einen Hinweis. Lokal bleibt die URL leer: Solange Agent 5 auf den
Live-Shop zeigt, würde „Freigegeben“ dort schreiben.

## Login

Die App nutzt dieselbe Zitadel-Applikation wie cf-review. Für die lokale Anmeldung braucht sie dort
die Redirect-URL `https://kaiguru-app.ddev.site/auth/callback` und die Post-Logout-URL
`https://kaiguru-app.ddev.site/` sowie in `.env.dev.local` (von Git ignoriert, DDEV überschreibt sie
nicht) die Werte `ZITADEL_ISSUER`, `ZITADEL_CLIENT_ID` und `ZITADEL_CLIENT_SECRET`.

Beim Login liest die App `shared.tenants`. Die Tabelle ist nach `tools/schema_laden.sh` leer, der
Mandant muss also einmal angelegt sein:
`INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'Demo');`

## Prüfungen

```bash
ddev exec vendor/bin/php-cs-fixer fix --dry-run --diff
ddev exec vendor/bin/phpstan analyse
ddev exec vendor/bin/phpunit
bash tests/Interop/Fernet/run.sh
```

## Regeln

- Die App verwaltet kein Datenbankschema, das bleibt bei `core/init/*.sql`. Deshalb nur Doctrine DBAL.
- Lokale Datenbank ist eine Wegwerf-PostgreSQL von DDEV mit dem echten Schema aus `core/init/`, ohne Daten.
- Kein AGPL-Header, das Projekt ist proprietär.
