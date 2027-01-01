# Installation — SEO-ContentFactory V2

> Schritt-für-Schritt-Anleitung für eine **frische Installation** des kompletten Stacks
> auf einem neuen Server. Für Architektur-Hintergrund siehe `docs/architecture.md`,
> für das Datenmodell `docs/datamodel.md`.

---

## 1. Voraussetzungen

- Linux-Server mit Docker + Docker Compose Plugin (`docker compose version`)
- ZFS- oder sonstiges Bind-Mount-Verzeichnis für persistente Daten, hier als
  `/mnt/docker/SEO-CF-v2` angenommen (siehe `docs/architecture.md` → Volume-Strategie)
- Externer Zugriff läuft über **direkte Portweiterleitung via deiner Firewall oder deinem Reverse-Proxy** — Firewall-/NAT-Regeln sind nicht Teil dieses Repos und müssen
  separat in deiner Firewall oder deinem Reverse-Proxy eingerichtet werden
- Ein laufendes **Zitadel** für SSO (self-hosted, `Docker-Stacks/docker-zitadel-login`)
- **Git-Checkout und Images:** Seit dem Umbau auf Images (#337) liegt der Code als Git-Checkout in `/opt/kaiguru`, die
  Images kommen aus der Registry. Der Ablauf für einen neuen Server steht in `docs/kaiguru/deployment.md`
  („Erstinstallation Kaiguru-Live“), dieses Dokument liefert die Einzelheiten dazu.

---

## 2. Docker-Netzwerk anlegen

Alle Sub-Stacks (`core`, `pipelines`, `agents`, `review`) kommunizieren über ein
gemeinsames externes Netzwerk, das **einmalig manuell** angelegt werden muss:

```bash
docker network create v2-net
```

---

## 3. Repo auf den Server bringen

**Veraltet (rsync):** Der frühere Weg per `rsync` ohne Git gilt nicht mehr. Der Server bekommt einen Git-Checkout in
`/opt/kaiguru` (`git clone`, dann `git reset --hard <tag>`) und aktualisiert sich mit `deploy/rollout.sh <tag>`, siehe
`docs/kaiguru/deployment.md`. Die Pfade in den folgenden Abschnitten (`/opt/SEO-ContentFactory-V2`) sind entsprechend
`/opt/kaiguru` zu lesen.

---

## 4. Volume-Verzeichnisse anlegen

```bash
mkdir -p /mnt/docker/SEO-CF-v2/{postgres,n8n,gsc-pipeline,matomo-pipeline,dataforseo-pipeline,google-ads-pipeline,sitecrawl-pipeline,sitecrawl-pipeline-sf-home,dify/app/storage,dify/db/data,dify/plugin-daemon,dify/redis/data}
# Dify-API und -Worker laufen als uid 1001, das Storage-Verzeichnis gehoert sonst root (500 bei der Ersteinrichtung)
chown -R 1001:1001 /mnt/docker/SEO-CF-v2/dify/app/storage
# Nur DEV: agent5-ca (oeffentliche mkcert-CA fuer den DDEV-Shop), auf Live nicht noetig
```

---

## 5. `.env` erstellen

```bash
cd /opt/SEO-ContentFactory-V2
cp .env.example .env
```

Dann `.env` mit echten Werten befüllen. Die Kommentare in `.env.example` erklären
Passwort-Generierung und Herkunft je Variable. Wichtige Punkte:

- **Zitadel-Client:** `ZITADEL_CLIENT_ID/SECRET` (App) muss **vor** dem Start als OIDC-Applikation in
  Zitadel angelegt sein, siehe Abschnitt 7.
- **`KAIGURU_APP_BASE_URL`** ist eine echte Pflichtvariable — die Symfony-App startet ohne sie nicht
  (`DEFAULT_URI` in `review/docker-compose.yml`).
- `.env` wird **nie committet** — pro Sub-Stack existiert ein Symlink darauf
  (`core/.env`, `pipelines/.env`, `agents/.env`, `review/.env` → `../.env`), die schon
  im Repo liegen.

---

## 6. Pipeline-Secrets (`.dlt/secrets.toml`)

Jede Pipeline hat zusätzlich eine `secrets.toml` (dlt-Konvention, getrennt von `.env`,
wird read-only in den Container gemountet):

```bash
cd pipelines
for p in bing dataforseo google_ads gsc impact_calculator matomo opportunity_detector shopware sitecrawl; do
  cp "$p/.dlt/secrets.toml.example" "$p/.dlt/secrets.toml"
done
```

**Die Zugangsdaten der Dienste stehen nicht mehr in diesen Dateien** (GSC, Matomo, Shopware, DataForSEO, Google Ads, Bing):
Sie liegen seit #158 verschlüsselt je Mandant in `shared.tenant_credentials` und werden in der App unter den
Mandanten-Zugangsdaten eingetragen. In jeder `secrets.toml` bleibt nur der Block `[destination.postgres.credentials]`
(Datenbank, Benutzer, Passwort, Host, Port), das Passwort ist `POSTGRES_PASSWORD` aus der `.env`. Das `xovi`-Verzeichnis
gibt es nicht mehr .

---

### Google-Refresh-Token erzeugen (Search Console, Google Ads)

In der Google Cloud Console „Search Console API“ und bei Bedarf „Google Ads API“ aktivieren, den Zustimmungsbildschirm
auf „In production“ stellen (sonst läuft der Token nach 7 Tagen ab) und einen OAuth-Client vom Typ **Desktop-App** anlegen.
Dann auf dem eigenen PC (Python 3, keine Pakete nötig), je Dienst einmal:

```bash
python3 deploy/google_refresh_token.py gsc   # Search Console
python3 deploy/google_refresh_token.py ads   # Google Ads
```

Client ID, Client Secret und den jeweiligen Token in der App unter den Zugangsdaten des Mandanten eintragen.

---

## 7. Zitadel-Client anlegen

Eine OIDC-Applikation im Zitadel-Projekt anlegen. Die Rollen heißen `rolle_main_admin`, `rolle_project_admin`,
`rolle_main_user`, `rolle_viewer` und je Mandant `tenant_<mandant>`, siehe Wiki `administration/rollen-und-rechte`:

### 7.1 cf-review

- Application-Typ **Web**, Authentication Method **Code** + PKCE
- **Auth Method (Token-Endpoint): Basic**
- Redirect-URI: `<KAIGURU_APP_BASE_URL>/auth/callback`
- Client-ID/Secret → `ZITADEL_CLIENT_ID` / `ZITADEL_CLIENT_SECRET` in `.env`

### 7.2 Auth Method — für jede Applikation (Web + Client Secret)

> ⚠️ **Stolperfalle:** Zitadel bietet bei serverseitigen "Web"-Applikationen mit Client Secret
> mehrere Token-Endpoint-Auth-Methoden an (u. a. Basic/Post). Wird das beim Anlegen nicht
> explizit auf **Basic** gesetzt, schlägt der Token-Austausch für Clients fehl, die
> `client_secret_basic` erwarten (u. a. `oauth2-proxy`, z. B. früher LibreCrawl) — ohne
> aussagekräftige Fehlermeldung im Client selbst. **Fix:** bei jeder neuen OIDC-Applikation
> dieses Typs (App, oauth2-proxy-Tools) die Auth Method
> explizit auf **Basic** stellen, nicht die Zitadel-Vorbelegung übernehmen.

### 7.3 Wichtiger Schalter für ALLE Applikationen — Token-Einstellungen

> ⚠️ **Stolperfalle, die zu stundenlanger Fehlersuche ohne sichtbaren Fehler führt:**
> Zitadel liefert Custom-Claims (z.B. Projekt-Rollen `urn:zitadel:iam:org:project:roles`)
> standardmäßig **nur** über den `/userinfo`-Endpoint, **nicht** im ID-Token. Clients, die
> Rollen aus dem ID-Token lesen, fallen dann lautlos auf die Default-Rolle zurück, ohne dass
> irgendwo ein Fehler auftaucht.
>
> **Fix:** Bei jeder Applikation unter **Token-Einstellungen** die Option
> **"Benutzerrollen im ID Token"** aktivieren.

---

## 8. Stack starten — Reihenfolge beachten

```bash
cd /opt/SEO-ContentFactory-V2

# 1. core zuerst — alles andere haengt an Postgres
cd core && docker compose up -d && cd ..

# 2. Postgres-Health abwarten, dann Passwoerter und die Datenbanken von Dify und n8n anlegen.
#    Beim ersten Start laeuft 003-logins.sql ohne Variablen und ueberspringt alles, die Rollen
#    bleiben ohne Login. Die Datei ist idempotent und wird jetzt mit Passwoertern wiederholt.
docker exec -i v2-postgres psql -U seo_dwh -d seo_warehouse \
  -v n8n_app_db_password="'<N8N_APP_DB_PASSWORD aus .env>'" \
  -v cf_review_password="'<CF_DB_PASSWORD aus .env>'" \
  -v cf_app_password="'<AGENT_DB_PASSWORD aus .env>'" \
  -v dify_pgvector_password="'<DIFY_PGVECTOR_PASSWORD aus .env>'" \
  -v n8n_db_password="'<N8N_DB_PASSWORD aus .env>'" \
  -f - < core/init/003-logins.sql

# 3. review (kaiguru-app + n8n)
cd review && docker compose up -d && cd ..

# 4. pipelines
cd pipelines && docker compose up -d && cd ..

# 5. agents (inkl. Dify — separates Compose-Profil, siehe agents/dify/.env.example)
cd agents && docker compose --profile dify up -d && cd ..
```

**Build vs. Start:** Services mit eigenem `Dockerfile` (kaiguru-app, Agenten, Pipelines)
brauchen beim allerersten Start `docker compose up -d --build`, danach reicht `up -d`.

---

## 9. Nacharbeiten nach dem ersten Start

1. **Marktsprachen und Marktcodes:** Die App übernimmt die Shopware-Sprach-UUIDs beim Speichern der
   Shopware-Zugangsdaten (Lesezugang, ein hinterlegter Schreibzugang hat Vorrang) und per Knopf auf der
   Zugangsdaten-Seite. Nichts von Hand in die Datenbank eintragen.
   In allen JSON-Feldern der Zugangsdaten gelten genau diese Marktcodes: `de`, `at`, `ch`,
   `international` (der Markt `en-INT`, nicht `en`) und `fr`, jeweils nur die Märkte des Mandanten.
   Bei „Domain-Markt-Zuordnung“ steht der Code rechts: `{"example.com": "international"}`.
2. **Erster Zitadel-Login** in der App testen, insbesondere dass ein Admin die Admin-Seiten sieht.
3. **n8n-Workflow importieren:** `n8n/workflows/cf-status-trigger.json` über die n8n-UI
   ("Import from File") einspielen. Der Workflow orchestriert die komplette Agenten-Pipeline
   inklusive automatischer Weiterleitung von Agent zu Agent, Retry (3 Versuche, dazwischen höchstens
   5 Sekunden Pause) und Fehler-Eskalation (siehe `docs/architecture.md` → Abschnitt n8n, Issue #21).
   Braucht drei einmalig anzulegende Credentials, die beim Import als Platzhalter
   (`PLACEHOLDER_SET_IN_N8N_UI`) markiert sind:
   - **Postgres n8n_app** (Nodes "Fehler protokollieren" und "Empfänger lesen"): Host `v2-postgres`, Port `5432`,
     Datenbank `seo_warehouse`, User `n8n_app`, Passwort = `N8N_APP_DB_PASSWORD` aus `.env`
     (Rolle muss zuvor per Schritt 8.2 auf LOGIN umgestellt sein)
   - **SMTP SEO-ContentFactory** (Node "Fehler-Benachrichtigung"): gleiche Zugangsdaten wie
     `SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD` aus `.env`
   - **Internal Agent Token** (alle 7 Agent-HTTP-Request-Nodes, Issue #237/#248): Credential-Typ
     "Header Auth", Feld `Name` = `X-Internal-Token`, Feld `Value` = `INTERNAL_AGENT_TOKEN` aus
     `.env`. Ohne diese Credential lehnen die Agenten (kein Host-Port mehr, siehe #237) jeden
     Aufruf mit 401/403 ab.
   Nach dem Verknüpfen aller drei Credentials den Workflow aktivieren.

   **Empfänger der Fehler-Mail setzen** (einmal je Instanz, vor dem ersten Lauf), sonst geht nie eine Mail raus:
   ```bash
   docker exec -i v2-postgres psql -U seo_dwh -d seo_warehouse \
     -c "UPDATE shared.platform_settings SET value = '<adresse>', updated_at = now() WHERE key = 'error_mail_to'"
   ```
   Leer lassen heißt: keine Mail. Jeder Agent-Fehler wird trotzdem in `<mandant>_cf.agent_errors` protokolliert.
   Der Mandant steht aus dem Webhook-Aufruf (`tenant`) im Betreff der Mail.

4. **Alarm-Workflow importieren:** `n8n/workflows/cf-alerts.json` genauso einspielen, mit den Credentials
   **Postgres n8n_app** und **SMTP SEO-ContentFactory** verknüpfen und aktivieren. Er prüft alle 5 Minuten und verschickt eine
   Sammel-Mail an denselben Empfänger:
   - Cronjob fehlerhaft, unbekannt oder überfällig: Wiederholung alle 4 Stunden.
   - Agentenfehler aller Mandanten: je Fehler einmal.
   - Sichtbarkeitsindex eines Mandanten mehr als 20 % unter der Vorwoche: einmal am Tag.

   Die Regeln stehen in `shared.due_alerts()`. Ist Postgres selbst nicht erreichbar, kommt keine Mail, die
   Ausführung steht dann in n8n auf Fehler.

---

## 10. Verifikation / Health-Checks

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}'   # alle Container "Up (healthy)" wo Healthcheck existiert
docker exec v2-postgres pg_isready -U seo_dwh
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8090/          # kaiguru-app
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:5678/         # n8n
```

---

## 11. Externer Zugriff

Portweiterleitung/NAT-Regeln in deiner Firewall oder deinem Reverse-Proxy für `kaiguru-app` (Port 8090) auf die feste Server-IP einrichten (nicht Teil dieses
Repos). Danach `KAIGURU_APP_BASE_URL` in der `.env` auf die echte externe Domain setzen — sie wird für
OAuth-Redirects gebraucht, ein Mismatch verhindert den Login.

---

## Bekannte Lücken (Stand dieser Doku)

- `docker compose depends_on`/Start-Reihenfolge ist nicht in allen Compose-Dateien
  automatisiert — die Reihenfolge in Abschnitt 8 manuell einhalten.
- Mehrere `.env`-Dateien pro Sub-Stack sind aktuell Symlinks auf eine zentrale `.env`
  (siehe Issue #47, noch nicht konsolidiert/vereinfacht).
