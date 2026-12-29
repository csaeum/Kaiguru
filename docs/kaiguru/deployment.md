# Deployment über Images

## Ablauf

1. `Build-Images` baut bei jedem Push auf `main` und bei jedem Tag `v*` alle eigenen Images
   (Liste: `deploy/images.txt`) und legt sie in der Container-Registry (GHCR) ab. Die Images aus
   `deploy/images-local.txt` (heute nur der Sitecrawl mit dem Spider) baut die CI nur zur Probe und lädt
   sie nie hoch, siehe unten.
2. Ein Rollout ist immer ein Git-Tag, siehe `docs/versioning.md`.
3. Auf Kaiguru: `cd /opt/kaiguru && deploy/rollout.sh vJJJJ-MM-X`.

Das Skript holt den Tag per Git, baut die Images aus `deploy/images-local.txt` selbst, setzt
`KAIGURU_IMAGE_TAG` in der `.env`, zieht die übrigen Images, startet die Stacks mit `--no-build` und danach
Ofelia neu. Enthält der Tag neue Dateien unter `core/init/`, bricht es ab. Migrationen werden nie automatisch
ausgeführt: erst einspielen, dann mit `--migrations-done` wiederholen.

**Zurückrollen:** `deploy/rollout.sh <alter Tag>`. Das betrifft nur Code und Konfiguration, nicht
das Datenbankschema. Fehlt das lokal gebaute Image des alten Tags, baut das Skript es aus dem Dockerfile
dieses Tags neu.

## Erstinstallation Kaiguru-Live (#488)

Reihenfolge für einen **neuen, leeren Server**. Jeder Schritt ist ein eigener Vorgang, vor Schritt 6 läuft nichts
gegen echte Daten. Die Einzelheiten stehen in `docs/setup.md` (Abschnitt in Klammern). Diese Reihenfolge ist noch nicht
auf dem echten Zielsystem gelaufen, der erste Aufbau prüft sie und korrigiert diese Seite.

1. **Server vorbereiten:** Docker mit Compose-Plugin **und Buildx** (der Rollout baut das Spider-Image selbst, siehe
   unten), Platz für Docker-Daten und Sicherungen, Zugriff auf `download.screamingfrog.co.uk`. `docker network create v2-net`
   und die Volume-Verzeichnisse unter `/mnt/docker/SEO-CF-v2` anlegen (`setup.md` Abschnitt 4). Dify läuft als uid 1001
   (`dify/app/storage`), den Besitzer vor dem ersten Start setzen.
2. **Zugänge:** `docker login` an der Registry (Token nur mit `package: read`) und ein Git-Remote mit Lesezugriff,
   siehe „Zugänge“.
3. **Checkout:** `git clone` nach `/opt/kaiguru`, dann `git reset --hard <tag>` auf das Release-Tag (nicht auf `main`).
4. **Secrets und `.env`:** `cp .env.example .env`, alle `CHANGE_ME` ersetzen, **eigene Werte für Live, nichts von DEV
   übernehmen**. Die Erzeugungsbefehle stehen als Kommentar bei jeder Variable in `.env.example`.
   - `TENANT_CREDENTIALS_ENCRYPTION_KEY` und `N8N_ENCRYPTION_KEY` werden **einmal** gesetzt und nie wieder geändert (sonst
     sind alle Zugangsdaten beziehungsweise n8n-Credentials unlesbar). Beide sofort sichern.
   - `AGENT_DB_PASSWORD`, `CF_DB_PASSWORD`, `DIFY_PGVECTOR_PASSWORD`, `N8N_APP_DB_PASSWORD`,
     `N8N_DB_PASSWORD` müssen den Passwörtern entsprechen, die in Schritt 6 an die Rollen vergeben werden.
   - `DIFY_API_KEY` entsteht erst nach der Dify-Einrichtung (Schritt 9) und wird danach nachgetragen.
   - `SHOPWARE_WRITE_ALLOWED_HOSTS` bleibt zunächst **leer** (Agent 5 greift dann auf keinen Shop zu), die `SHOPWARE_DEV_*`-Werte
     bleiben dauerhaft leer. Die echte Shop-Domain kommt erst nach der Schreibprobe in Schritt 12 hinein.
   - Dazu `agents/dify/.env` (aus `agents/dify/.env.example`) und je Pipeline eine `.dlt/secrets.toml` aus der
     `.example`-Datei (nur der Postgres-Zugang, die Zugangsdaten der Dienste liegen verschlüsselt in der Datenbank,
     `setup.md` Abschnitt 6). Die Pipeline-Verzeichnisse stehen im Repo: `bing`, `dataforseo`, `google_ads`, `gsc`,
     `impact_calculator`, `matomo`, `opportunity_detector`, `shopware`, `sitecrawl`.
5. **Zitadel:** eigene Anwendung für Live (Redirect `<KAIGURU_APP_BASE_URL>/auth/callback`, Token-Endpoint **Basic**,
   „Benutzerrollen im ID Token“ an) und die vier Rollen `rolle_main_admin`, `rolle_project_admin`, `rolle_main_user`,
   `rolle_viewer`, dazu je Mandant `tenant_<slug>` (`setup.md` Abschnitt 7). Ohne `rolle_main_admin` kommt niemand als
   Hauptadmin hinein.
6. **Datenbank:** Nur `core` starten (`cd core && docker compose up -d`). Der Init läuft ohne Passwörter durch, danach die
   Passwörter der Rollen setzen, `migrate.sh --baseline` und die Vorlage bauen (siehe „Neue Datenbank (Live)“ unten).
   Das muss **vor** dem Rollout passieren: `deploy/rollout.sh` startet `pipelines`, `agents` und `review` zuerst und
   `core` zuletzt, ohne Datenbank und ohne die Rollen-Passwörter fänden die Dienste keinen Zugang.
7. **Rollout:** `deploy/rollout.sh <tag>` (baut das Spider-Image, zieht die übrigen Images, startet alle Stacks,
   startet Ofelia neu).
8. **Dify-Dienste:** Alle sieben Dify-Dienste hängen am Compose-Profil `dify`. `rollout.sh` setzt das Profil selbst
   (`COMPOSE_PROFILES=dify`), Dify startet also mit Schritt 7. Dafür muss `agents/dify/.env` vorhanden sein (Schritt 4),
   sonst bricht der Rollout beim Stack `agents` ab. Wer `agents` von Hand startet, braucht weiter
   `docker compose --profile dify up -d`. Nach jeder Neuerstellung eines Containers mit Ofelia-Labels
   `docker restart v2-ofelia`.
9. **Dify einrichten:** Ersteinrichtung in der Oberfläche (erreichbar nur per SSH-Tunnel auf `127.0.0.1`), den Workflow aus `agents/dify/kaiguru-content-creator.yml` importieren (Studio, „DSL-Datei
   importieren“). Die Datei enthält keine Schlüssel: das Plugin `langgenius/mistralai` installieren und den eigenen
   Mistral-Schlüssel eintragen. Danach prüfen, dass im LLM-Knoten das feste Modell „Mistral Large 3 2512“ steht und der
   Start-Knoten für `system_prompt` und `user_prompt` je 48000 Zeichen erlaubt (Dify), mit
   „Test ausführen“ prüfen und veröffentlichen. Dann den API-Key erzeugen, als `DIFY_API_KEY` in die `.env` eintragen und
   `docker compose up -d agent2 agent3` im Verzeichnis `agents` (neue Variablen werden nur beim Neuerstellen gelesen).
   Wird der Workflow geändert, die Datei neu exportieren (ohne Secrets) und im Repo ersetzen.
10. **n8n:** Workflows `n8n/workflows/cf-status-trigger.json` und `cf-alerts.json` importieren, die drei Credentials anlegen (Postgres `n8n_app`,
    SMTP, Header Auth `X-Internal-Token`), beide Workflows aktivieren, den API-Key (Settings, API) als `N8N_API_KEY` eintragen und den
    Empfänger der Fehler-Mail in `shared.platform_settings` setzen (`setup.md` Abschnitt 9, Punkt 5).
11. **Prüfen:** `docker ps` (alle Container `Up`), `GET /healthz` der App, erste Anmeldung über Zitadel, Seite
    „Status“ in der App. Erst danach den Wizard benutzen und die Mandanten anlegen (letzter Punkt der Reihenfolge unter
    „Neue Datenbank (Live)“).
12. **Daten und Schreibschutz:** Zugangsdaten je Mandant eintragen (`shopware_write` zuletzt), Backfill (#174) mit GSC zuerst,
    Kostenplan für DataForSEO (Kommentar in #488), Sitecrawl-Lizenz (#485). Erst nach erfolgreicher Schreib- und
    Restore-Probe an einer DDEV-Seite (für Deutsch und `fr-FR` am 2026-12-27 gelaufen) die echte Shop-Domain in
    `SHOPWARE_WRITE_ALLOWED_HOSTS` eintragen und `docker compose up -d agent5`.
13. **Zurückrollen des Erstaufbaus:** Scheitert Schritt 6 oder 7, ist der Server noch leer: `docker compose down -v` je Stack
    und das Verzeichnis `/mnt/docker/SEO-CF-v2/postgres` leeren, danach von Schritt 6 an neu. Nach dem Eintragen von
    Zugangsdaten und dem Backfill gibt es keinen Weg zurück außer der Sicherung (#487).

## Migrationen und Mandanten-Vorlage (Issue #321)

Zwei Betreiber-Skripte, beide laufen mit Admin-Rechten (`seo_dwh`) über den Postgres-Container:

- `deploy/migrate.sh` zeigt an, welche Dateien aus `core/init/` auf dieser Datenbank noch fehlen
  (`shared.schema_migrations`), `--apply` führt sie der Reihe nach aus und trägt sie ein, `--baseline` trägt den
  Bestand einmalig ein, ohne ihn auszuführen. `rollout.sh` führt weiter nie Migrationen aus.
- `deploy/build-tenant-template.sh` baut die Klonvorlage für neue Mandanten:
  `docker exec -i v2-postgres bash -s -- [--rebuild | --drop-reference] < deploy/build-tenant-template.sh`

**Neue Datenbank, Reihenfolge:**

1. Postgres startet, `core/init/` läuft durch (legt auch die leeren Schemas `demo*` an). Auf einer frischen
   Datenbank laufen dabei **alle** Dateien. Der Init
   bekommt keine Passwörter (der CI-Schritt „Erster Start mit dem echten Entrypoint“ sichert das ab).
2. Passwörter der Rollen setzen: `cf_review`, `cf_app` und `dify_vector` (zusätzlich `n8n_app`, `n8n`)
   bleiben nach dem Init ohne Login. Der `psql -v …`-Aufruf steht in `docs/setup.md`, Abschnitt 8, Schritt 2.
3. `deploy/migrate.sh --baseline` (die Init-Dateien sind gelaufen, aber nicht eingetragen).
4. `deploy/build-tenant-template.sh` baut die Vorlage aus den leeren `demo*`-Schemas.
5. `deploy/build-tenant-template.sh --drop-reference` entfernt die leeren Schemas. Das Skript bricht ab, wenn die
   Vorlage fehlt, `demo` schon registriert ist oder dort Daten liegen. Erst danach kann der Wizard den
   Mandanten `demo` selbst anlegen.
6. Im Admin-Bereich unter „Mandanten" alle Mandanten anlegen, jeweils mit den passenden Märkten.

**GSC-KI-Daten (Issue #215), Live:** Nach dem Anlegen der Mandanten und dem Eintragen der GSC-Zugangsdaten einmal
`docker exec v2-gsc-pipeline python gsc_ai.py --backfill` ausführen. Ohne den Backfill beginnt die Reihe erst mit dem
ersten täglichen Lauf (`gsc-ai-daily`, 06:15). Migration z20 legt die Tabelle in allen Mandanten und in der Vorlage an,
die Ofelia-Labels greifen erst nach `docker restart v2-ofelia`.

Ein Wizard-Mandant gehört der App-Rolle `cf_review`, nicht dem Betreiber. Spätere Migrationen laufen als `seo_dwh`
(Superuser) und treffen ihn über `shared.migration_targets()`.

## Sicherung und Wiederherstellung (#487)

**Was gesichert wird:** Der Job `db-backup` (01:30 UTC) sichert alle Datenbanken von `v2-postgres` und die Rollen nach
`BACKUP_DIR` (`daily/JJJJ-MM-TT`, 14 Stände, und `monthly/JJJJ-MM`, 6 Stände). Ein Fehler oder ein ausgefallener Lauf
kommt als Alarm-Mail. `globals.sql` enthält die Passwort-Hashes der Rollen, die Dateien sind nur für root lesbar.

**Nicht enthalten:** die Datenbank von Dify (`v2-dify-db`), die Dateien unter `/mnt/docker/SEO-CF-v2`, `.env` und
`.dlt/secrets.toml`. Dafür ist das Backup des ganzen Servers da. Den `TENANT_CREDENTIALS_ENCRYPTION_KEY`
zusätzlich im Passwortmanager ablegen, ohne ihn sind die Zugangsdaten nach einem Restore unlesbar.

**Von Hand sichern und prüfen** (auf dem Server, im Verzeichnis `/opt/kaiguru`):

```bash
docker exec v2-postgres bash /cron/db-backup.sh
deploy/restore-test.sh            # neuester Stand, oder ein Verzeichnis als Argument
```

`restore-test.sh` spielt den Stand in einen Wegwerf-Container ein und prüft, ob sich die Zugangsdaten entschlüsseln
lassen. Am laufenden System ändert es nichts. Vor dem Livegang einmal ausführen, danach nach jeder größeren Umstellung.

**Wiederherstellen:** erst `globals.sql` mit `psql` einspielen, dann je Datenbank `pg_restore --create`. Die Schritte stehen
ausführbar in `deploy/restore-test.sh`.

**Speicherplatz:** `disk-check` prüft stündlich die Platte der Datenbank und das Sicherungsziel, Grenze
`DISK_ALERT_PERCENT` (Standard 85).

**Einmalig bei bestehender Datenbank:** Migration `z27` einspielen, `core` neu erstellen (`docker compose up -d`, Postgres
startet dabei kurz neu), `docker restart v2-ofelia`.

## Was wo liegt

| Inhalt | Ort |
|---|---|
| Python-Code, `pipelines/_shared` | im Image |
| Compose-Dateien, `core/init`, `VERSION`, Agent-3-Prompts für die App | Git-Checkout in `/opt/kaiguru` |
| `.env`, `agents/dify/.env`, `pipelines/*/.dlt/` | nur auf dem Server, von Git ignoriert |

Screaming Frog steckt im Sitecrawl-Image (Version und Prüfsumme im Dockerfile). Die Lizenz kommt aus der `.env`, das Home-Verzeichnis `/mnt/docker/SEO-CF-v2/sitecrawl-pipeline-sf-home` bleibt auf dem Host (siehe Wiki `betrieb/sitecrawl-lizenz`).

## Images, die nur auf dem Zielsystem gebaut werden (#486)

Das Sitecrawl-Image enthält den Spider von Screaming Frog und darf nach EULA 3.3 nicht in die Registry. Es steht
deshalb in `deploy/images-local.txt` statt in `deploy/images.txt`. Ein weiteres Image, das nicht hochgeladen werden
darf, gehört in dieselbe Liste.

- **CI:** `Build-Images` baut die Liste bei jedem Lauf als `check-<sha>` und löscht das Image wieder. So bricht das
  Dockerfile nicht unbemerkt. Hochgeladen wird nichts (`build-images.sh` verweigert `PUSH=1` ohne Registry).
- **Rollout:** `rollout.sh` baut die Liste nach dem Auschecken des Tags und vor der Änderung der `.env` als
  `kaiguru-sitecrawl-pipeline:<tag>`. Ein vorhandenes Image bleibt, ein wiederholter Rollout dauert dadurch nicht
  länger. Der Build braucht gut drei Minuten.
- **Compose:** Der Dienst nutzt den lokalen Namen mit `pull_policy: never`, `pull` und `up` greifen nie auf die
  Registry zu.
- **Scheitert der Build** (zum Beispiel weil die Download-Adresse der festen Spider-Version auf eine neuere
  weiterleitet und die Prüfsumme nicht mehr passt), bricht der Rollout ab, bevor etwas geändert ist. Das laufende
  System bleibt unverändert. Behoben wird es im Dockerfile des Tags: `SF_VERSION` und `SF_SHA256` gemeinsam anheben.
- **Voraussetzungen auf dem Server:** Docker Buildx (`docker-buildx-plugin`), Zugriff auf
  `download.screamingfrog.co.uk` und Platz: das Image ist rund 2,8 GB groß, jeder Tag legt ein weiteres an. Alte Tags
  räumt niemand automatisch ab, sie sind die Rückfalllösung. Nicht mehr gebrauchte entfernt man mit
  `docker image rm kaiguru-sitecrawl-pipeline:<alter Tag>`.
- **Lizenz:** Ein Build verbraucht keine Lizenz, sie kommt erst zur Laufzeit. Ein neu gebautes Image ändert die
  Geräte-Kennung nicht, weil `machine-id.txt` im Bind-Mount liegt. Es läuft weiterhin genau ein Container mit der
  Lizenz.

## Zugänge

- **Registry:** `ghcr.io/csaeum/kaiguru-<name>:<tag>`. Die Organisation
  `Images` ist auch für künftige Projekte gedacht und muss privat bleiben, weil die Images den Quellcode enthalten und Pakete die
  Sichtbarkeit ihres Besitzers erben.
- **CI:** Repo-Secrets `REGISTRY_USER` und `REGISTRY_TOKEN` (Token mit Recht `package: write`).
- **Kaiguru:** eigener Token mit `package: read` und `repository: read`, einmal per `docker login`
  hinterlegt und in der Git-Remote-URL.

## Einmalige Umstellung von `/opt/kaiguru`

Die Schritte stehen im Issue #337 und sind ein eigener, mit Christian abgestimmter Vorgang. Vorher
prüfen, dass `git status` keine Datei überschreibt, die nur auf dem Server existiert und nicht von
Git ignoriert wird.

Der Server braucht einmalig `git reset --hard <tag>`. Ein einfacher `git reset` setzt nur `HEAD`, die
Dateien blieben alt, auch die Compose-Dateien. `deploy/rollout.sh` bricht deshalb ab, solange kein
Commit ausgecheckt ist oder getrackte Dateien von `HEAD` abweichen.
