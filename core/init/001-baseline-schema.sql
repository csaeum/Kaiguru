-- This file is part of Kaiguru.
--
-- (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
--
-- This source file is subject to the GNU Affero General Public License v3
-- that is bundled with this source code in the file LICENSE.
--
-- Baseline: roles and schema of the database seo_warehouse.
-- The reference schemas demo / demo_cf are the source of the tenant template
-- (deploy/build-tenant-template.sh), which drops them again on a new installation.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dwh_reader') THEN
        CREATE ROLE dwh_reader NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'cf_app') THEN
        CREATE ROLE cf_app NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'cf_review') THEN
        CREATE ROLE cf_review NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'n8n_app') THEN
        CREATE ROLE n8n_app NOLOGIN;
    END IF;
END
$$;

GRANT CONNECT ON DATABASE seo_warehouse TO dwh_reader;
GRANT CONNECT ON DATABASE seo_warehouse TO cf_app;
GRANT CREATE,CONNECT ON DATABASE seo_warehouse TO cf_review;
GRANT CONNECT ON DATABASE seo_warehouse TO n8n_app;

-- PostgreSQL database dump

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

CREATE SCHEMA demo;

COMMENT ON SCHEMA demo IS 'SEO-DWH: GSC, XOVI, Matomo, Shopware-Import';

CREATE SCHEMA demo_cf;

COMMENT ON SCHEMA demo_cf IS 'ContentFactory-Management: cf_tasks, content_drafts, backups';

CREATE SCHEMA shared;

COMMENT ON SCHEMA shared IS 'Mandantenuebergreifend (spaetere Erweiterungen)';

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';

CREATE FUNCTION demo.normalize_url(u text) RETURNS text
    LANGUAGE sql IMMUTABLE
    AS $_$
    SELECT rtrim(regexp_replace(regexp_replace(lower(split_part(u, '?', 1)),
        '^https?://(www\.)?', ''), '/$', ''), '/');
$_$;

COMMENT ON FUNCTION demo.normalize_url(u text) IS 'Entfernt Schema, www-Praefix, Trailing Slash und Query-String fuer URL-Vergleiche.';

CREATE FUNCTION demo_cf.cf_seo_opportunities_touch() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$;

CREATE FUNCTION demo_cf.cf_tasks_log_status_change() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        INSERT INTO demo_cf.cf_task_status_history (task_id, old_status, new_status)
        VALUES (NEW.id, OLD.status, NEW.status);
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION demo_cf.cf_tasks_touch() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    IF NEW.status = 'published' AND NEW.status IS DISTINCT FROM OLD.status THEN
        NEW.published_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION demo_cf.content_drafts_touch() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    IF NEW.status = 'approved' AND NEW.status IS DISTINCT FROM OLD.status THEN
        NEW.approved_at := clock_timestamp();
    END IF;
    IF NEW.status = 'rejected' AND NEW.status IS DISTINCT FROM OLD.status THEN
        NEW.rejected_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION shared.apply_template_default_acls(p_slug text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $_$
DECLARE
    pair    text[];
    acl     record;
    target  text;
    grantee text;
    kind    text;
BEGIN
    IF p_slug !~ '^[a-z_][a-z0-9_]{0,40}$' OR p_slug LIKE 'tenant\_template%' OR p_slug LIKE 'pg\_%' THEN
        RAISE EXCEPTION 'Mandantenname % ist nicht erlaubt', p_slug;
    END IF;

    -- Je Paar: Quelle (Vorlage), Ziel (Mandant). Beide Schemas des Mandanten muessen existieren
    -- und dem Aufrufer gehoeren. Damit lassen sich ueber diese Funktion nur Schemas veraendern,
    -- die der Aufrufer ohnehin selbst angelegt hat, nie shared oder ein fremder Mandant.
    FOREACH pair SLICE 1 IN ARRAY ARRAY[
        ARRAY['tenant_template', p_slug],
        ARRAY['tenant_template_cf', p_slug || '_cf']
    ] LOOP
        IF to_regnamespace(pair[1]) IS NULL THEN
            RAISE EXCEPTION 'Die Vorlage % fehlt (deploy/build-tenant-template.sh)', pair[1];
        END IF;
        IF to_regnamespace(quote_ident(pair[2])) IS NULL THEN
            RAISE EXCEPTION 'Das Schema % existiert nicht', pair[2];
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner
            WHERE n.nspname = pair[2] AND r.rolname = session_user
        ) THEN
            RAISE EXCEPTION 'Das Schema % gehoert nicht dem Aufrufer', pair[2];
        END IF;
        target := pair[2];

        FOR acl IN
            SELECT pg_get_userbyid(d.defaclrole) AS owner_role,
                   d.defaclobjtype               AS object_type,
                   x.grantee,
                   x.privilege_type
            FROM pg_default_acl d
            CROSS JOIN LATERAL aclexplode(d.defaclacl) x
            WHERE d.defaclnamespace = to_regnamespace(pair[1])
        LOOP
            kind := CASE acl.object_type
                        WHEN 'r' THEN 'TABLES'
                        WHEN 'S' THEN 'SEQUENCES'
                        WHEN 'f' THEN 'FUNCTIONS'
                        WHEN 'T' THEN 'TYPES'
                    END;
            CONTINUE WHEN kind IS NULL;
            grantee := CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(acl.grantee)) END;
            CONTINUE WHEN acl.grantee <> 0 AND pg_get_userbyid(acl.grantee) = acl.owner_role;

            EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT %s ON %s TO %s',
                           acl.owner_role, target, acl.privilege_type, kind, grantee);
        END LOOP;
    END LOOP;
END;
$_$;

COMMENT ON FUNCTION shared.apply_template_default_acls(p_slug text) IS 'Uebernimmt die Standardrechte (pg_default_acl) der Vorlage tenant_template* auf die Schemas <slug> und <slug>_cf. SECURITY DEFINER, damit der Wizard (cf_review) ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh ausloesen kann. Arbeitet nur auf Schemas, die dem Aufrufer gehoeren.';

CREATE FUNCTION shared.due_alerts() RETURNS TABLE(alert_key text, message text)
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $_$
#variable_conflict use_column
DECLARE
    target record;
    drop_percent double precision;
BEGIN
    -- Cronjobs with a failed or unknown state.
    RETURN QUERY
    SELECT 'cron-error:' || c.job_name,
           format('Cronjob %s (%s): %s', c.job_name, c.status,
                  coalesce(replace(left(c.last_error, 200), E'\n', ' '), '(keine Fehlermeldung)'))
      FROM shared.cf_cron_status c
     WHERE c.status IN ('error', 'unknown')
       AND NOT EXISTS (SELECT 1 FROM shared.alert_state s
                        WHERE s.alert_key = 'cron-error:' || c.job_name
                          AND s.last_sent_at > now() - interval '4 hours')
     ORDER BY c.job_name;

    -- Jobs that did not run for more than twice their interval. The interval comes
    -- from the schedule column: day of month set = monthly, weekday set = weekly, else daily.
    RETURN QUERY
    SELECT 'cron-overdue:' || c.job_name,
           format('Cronjob %s ueberfaellig, zuletzt aktiv %s. Ofelia pruefen (docs/).',
                  c.job_name, to_char(c.updated_at, 'YYYY-MM-DD HH24:MI'))
      FROM shared.cf_cron_status c
     WHERE c.updated_at < now() - CASE
               WHEN split_part(c.schedule, ' ', 4) <> '*' THEN interval '60 days'
               WHEN split_part(c.schedule, ' ', 6) <> '*' THEN interval '14 days'
               ELSE interval '48 hours'
           END
       AND NOT EXISTS (SELECT 1 FROM shared.alert_state s
                        WHERE s.alert_key = 'cron-overdue:' || c.job_name
                          AND s.last_sent_at > now() - interval '4 hours')
     ORDER BY c.job_name;

    FOR target IN
        SELECT t.dwh_schema, t.cf_schema
          FROM shared.migration_targets() t
         WHERE t.dwh_schema NOT LIKE 'tenant\_template%'
    LOOP
        -- Agent errors of the last 24 hours, each reported once. The timestamp in the key keeps a
        -- tenant that was removed and created again (ids start over) from being silenced.
        IF to_regclass(format('%I.agent_errors', target.cf_schema)) IS NOT NULL THEN
            RETURN QUERY EXECUTE format(
                $q$
                SELECT k.key,
                       format('%%s: %%s (Task %%s): %%s', %1$L, e.agent, coalesce(e.task_id::text, '-'),
                              coalesce(replace(left(e.error_message, 200), E'\n', ' '), '(keine Fehlermeldung)'))
                  FROM %2$I.agent_errors e
                 CROSS JOIN LATERAL (
                       SELECT 'agent:' || %1$L || ':' || e.id || ':' || extract(epoch FROM e.created_at) AS key
                  ) k
                 WHERE e.created_at >= now() - interval '24 hours'
                   AND NOT EXISTS (SELECT 1 FROM shared.alert_state s WHERE s.alert_key = k.key)
                 ORDER BY e.id
                $q$, target.dwh_schema, target.cf_schema);
        END IF;

        -- Visibility index of any market more than 20 percent below the value a week before.
        IF to_regclass(format('%I.own_visibility_index', target.dwh_schema)) IS NOT NULL THEN
            EXECUTE format(
                $q$
                WITH latest_date AS (
                    SELECT max(date) AS d FROM %1$I.own_visibility_index
                     WHERE visibility_score_current IS NOT NULL
                ),
                latest AS (
                    SELECT o.sales_channel, o.visibility_score_current AS score
                      FROM %1$I.own_visibility_index o, latest_date
                     WHERE o.date = latest_date.d
                ),
                previous AS (
                    SELECT DISTINCT ON (o.sales_channel) o.sales_channel, o.visibility_score_current AS score
                      FROM %1$I.own_visibility_index o, latest_date
                     WHERE o.date <= latest_date.d - 7 AND o.visibility_score_current IS NOT NULL
                     ORDER BY o.sales_channel, o.date DESC
                )
                SELECT min((l.score - p.score) / p.score * 100)
                  FROM latest l
                  JOIN previous p USING (sales_channel)
                 WHERE p.score > 0
                $q$, target.dwh_schema) INTO drop_percent;

            IF drop_percent < -20
               AND NOT EXISTS (SELECT 1 FROM shared.alert_state s
                                WHERE s.alert_key = 'visibility:' || target.dwh_schema
                                  AND s.last_sent_at > now() - interval '24 hours') THEN
                alert_key := 'visibility:' || target.dwh_schema;
                message := format('%s: Sichtbarkeitsindex %s %% gegenueber der Vorwoche.',
                                  target.dwh_schema, round(drop_percent::numeric));
                RETURN NEXT;
            END IF;
        END IF;
    END LOOP;
END
$_$;

COMMENT ON FUNCTION shared.due_alerts() IS 'Faellige Alarm-Meldungen aller Mandanten fuer den n8n-Workflow cf-alerts.';

CREATE FUNCTION shared.mark_alerts_sent(p_keys jsonb) RETURNS void
    LANGUAGE sql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
    INSERT INTO shared.alert_state (alert_key, last_sent_at)
    SELECT DISTINCT k, now() FROM jsonb_array_elements_text(p_keys) AS k
    ON CONFLICT (alert_key) DO UPDATE SET last_sent_at = excluded.last_sent_at;

    -- No repeat rule looks back further than a day.
    DELETE FROM shared.alert_state WHERE last_sent_at < now() - interval '7 days';
$$;

COMMENT ON FUNCTION shared.mark_alerts_sent(p_keys jsonb) IS 'Vermerkt verschickte Alarm-Meldungen, p_keys ist ein JSON-Array der Schluessel.';

CREATE FUNCTION shared.migration_targets() RETURNS TABLE(dwh_schema text, cf_schema text)
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
    -- Registrierte Mandanten, deren beide Schemas existieren.
    SELECT t.slug::text, (t.slug || '_cf')::text
    FROM shared.tenants t
    WHERE to_regnamespace(quote_ident(t.slug)) IS NOT NULL
      AND to_regnamespace(quote_ident(t.slug || '_cf')) IS NOT NULL
    UNION
    -- Die Klonvorlage fuer neue Mandanten.
    SELECT 'tenant_template'::text, 'tenant_template_cf'::text
    WHERE to_regnamespace('tenant_template') IS NOT NULL
      AND to_regnamespace('tenant_template_cf') IS NOT NULL
    UNION
    -- Die bei der Initialisierung angelegten Schemas, solange kein Mandant demo
    -- registriert ist (Zwischenzustand auf einer frischen Datenbank vor dem Bau der Vorlage).
    SELECT 'demo'::text, 'demo_cf'::text
    WHERE to_regnamespace('demo') IS NOT NULL
      AND to_regnamespace('demo_cf') IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM shared.tenants WHERE slug = 'demo')
    ORDER BY 1
$$;

COMMENT ON FUNCTION shared.migration_targets() IS 'Schemas, die eine mandantenbezogene Migration trifft: alle registrierten Mandanten, die Vorlage tenant_template und die initialen demo-Schemas, falls noch nicht registriert.';

SET default_tablespace = '';

SET default_table_access_method = heap;

CREATE TABLE demo.ai_visibility_index (
    sales_channel text NOT NULL,
    date date NOT NULL,
    checked_keywords integer NOT NULL,
    ai_overview_present_count integer NOT NULL,
    ai_overview_cited_count integer NOT NULL,
    llm_mention_count integer,
    ai_visibility_score double precision,
    formula_version smallint DEFAULT 1 NOT NULL
);

COMMENT ON TABLE demo.ai_visibility_index IS 'Aggregierter AI-Sichtbarkeitsindex je Sales-Channel/Woche, analog own_visibility_index aber eigenstaendiges Signal -- misst Zitierfaehigkeit in KI-Antworten, nicht organisches Ranking. Berechnet in pipelines/dataforseo/dataforseo_ai_visibility.py aus dataforseo_ai_citations. Formel: docs/datamodel.md.';

CREATE TABLE demo.audit_findings (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    url text NOT NULL,
    check_name text NOT NULL,
    severity text,
    detail text,
    audited_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.audit_findings IS 'Audit-Schwaechen je Seite (Pipeline/Agent 1).';

CREATE SEQUENCE demo.audit_findings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.audit_findings_id_seq OWNED BY demo.audit_findings.id;

CREATE TABLE demo.bing_crawl_stats (
    sales_channel text NOT NULL,
    date date NOT NULL,
    crawled_pages integer,
    crawl_errors integer,
    in_index integer,
    in_links integer,
    code_2xx integer,
    code_301 integer,
    code_302 integer,
    code_4xx integer,
    code_5xx integer,
    blocked_by_robots_txt integer,
    dns_failures integer,
    connection_timeout integer,
    contains_malware integer,
    all_other_codes integer
);

COMMENT ON TABLE demo.bing_crawl_stats IS 'Bing: Crawl-Statistik des Bingbot je Tag (GetCrawlStats).';

CREATE TABLE demo.bing_daily (
    sales_channel text NOT NULL,
    date date NOT NULL,
    clicks integer NOT NULL,
    impressions integer NOT NULL
);

COMMENT ON TABLE demo.bing_daily IS 'Bing: Klicks und Impressionen je Tag (GetRankAndTrafficStats), Issue #412.';

CREATE TABLE demo.bing_pages (
    sales_channel text NOT NULL,
    date date NOT NULL,
    url text NOT NULL,
    clicks integer NOT NULL,
    impressions integer NOT NULL,
    avg_impression_position numeric(8,2),
    avg_click_position numeric(8,2)
);

COMMENT ON TABLE demo.bing_pages IS 'Bing: Seiten je Tag (GetPageStats).';

CREATE TABLE demo.bing_queries (
    sales_channel text NOT NULL,
    date date NOT NULL,
    query text NOT NULL,
    clicks integer NOT NULL,
    impressions integer NOT NULL,
    avg_impression_position numeric(8,2),
    avg_click_position numeric(8,2)
);

COMMENT ON TABLE demo.bing_queries IS 'Bing: Suchanfragen je Tag (GetQueryStats). avg_*_position: -1 von Bing wird als NULL gespeichert.';

CREATE TABLE demo.dataforseo_competitor_sources (
    id bigint CONSTRAINT competitor_sources_id_not_null NOT NULL,
    sales_channel text CONSTRAINT competitor_sources_sales_channel_not_null NOT NULL,
    competitor text CONSTRAINT competitor_sources_competitor_not_null NOT NULL,
    base_url text CONSTRAINT competitor_sources_base_url_not_null NOT NULL,
    keyword_limit integer DEFAULT 0 CONSTRAINT competitor_sources_keyword_limit_not_null NOT NULL,
    active boolean DEFAULT true CONSTRAINT competitor_sources_active_not_null NOT NULL,
    created_at timestamp with time zone DEFAULT now() CONSTRAINT competitor_sources_created_at_not_null NOT NULL,
    source text DEFAULT 'manual'::text NOT NULL,
    status text DEFAULT 'confirmed'::text NOT NULL,
    status_changed_at timestamp with time zone,
    last_seen_at timestamp with time zone,
    intersections integer,
    avg_position double precision,
    shared_etv double precision,
    own_shared_etv double precision,
    domain_etv double precision,
    domain_keywords integer,
    CONSTRAINT dataforseo_competitor_sources_source_check CHECK ((source = ANY (ARRAY['manual'::text, 'dataforseo_auto'::text]))),
    CONSTRAINT dataforseo_competitor_sources_status_check CHECK ((status = ANY (ARRAY['candidate'::text, 'confirmed'::text, 'rejected'::text])))
);

COMMENT ON TABLE demo.dataforseo_competitor_sources IS 'Kuratierte + automatisch erkannte Konkurrenz-Domains je Sales-Channel - editierbar in cf-review /admin/dataforseo. keyword_limit=0 (Default) heisst: dieser Konkurrent wird nicht abgefragt, kostet nichts.';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.source IS 'manual = in cf-review von Hand angelegt. dataforseo_auto = automatisch erkannt via dataforseo_labs/google/competitors_domain/live (pipelines/dataforseo/dataforseo_competitor_discovery.py) - wird bei erneuten Laeufen nie ueberschrieben, manuelle Eintraege haben Vorrang.';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.status IS 'candidate = vorgeschlagen, ungeprueft; confirmed = bestaetigt, wird abgefragt; rejected = verworfen, wird nie wieder vorgeschlagen.';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.last_seen_at IS 'Letzte automatische Erkennung, in der diese Domain auftauchte (competitors_domain).';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.intersections IS 'Anzahl gemeinsamer Keywords mit der eigenen Domain im Markt (competitors_domain, intersections).';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.avg_position IS 'Durchschnittliche Position der Konkurrenz auf den gemeinsamen Keywords (competitors_domain, avg_position).';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.shared_etv IS 'Geschaetzter Traffic der Konkurrenz auf den gemeinsamen Keywords (competitors_domain, competitor_metrics.organic.etv).';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.own_shared_etv IS 'Geschaetzter eigener Traffic auf denselben gemeinsamen Keywords (competitors_domain, metrics.organic.etv).';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.domain_etv IS 'Geschaetzter organischer Traffic der Konkurrenz-Domain insgesamt im Markt (competitors_domain, full_domain_metrics.organic.etv).';

COMMENT ON COLUMN demo.dataforseo_competitor_sources.domain_keywords IS 'Anzahl organisch rankender Keywords der Konkurrenz-Domain insgesamt im Markt (competitors_domain, full_domain_metrics.organic.count).';

ALTER TABLE demo.dataforseo_competitor_sources ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME demo.competitor_sources_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

CREATE TABLE demo.crawl_pages (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    url text NOT NULL,
    title text,
    word_count integer,
    markdown text,
    crawled_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.crawl_pages IS 'Gecrawlte Seiten (Agent 1).';

CREATE SEQUENCE demo.crawl_pages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.crawl_pages_id_seq OWNED BY demo.crawl_pages.id;

CREATE TABLE demo.dataforseo_ai_citation_items (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    keyword text NOT NULL,
    date date NOT NULL,
    item_index smallint NOT NULL,
    model_name text,
    question text,
    answer text,
    sources text[]
);

COMMENT ON TABLE demo.dataforseo_ai_citation_items IS 'Detail-Ebene je KI-Antwort-Item: model_name/question/answer/sources aus DataForSEOs LLM-Mentions-Antwort, DELETE+INSERT je Lauf (analog dataforseo_competitor_keywords), kein History-Tracking -- nur der aktuelle Stand zaehlt. Quelle fuer die neue cf-review-Detailseite /admin/dataforseo/ai/detail.';

CREATE SEQUENCE demo.dataforseo_ai_citation_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.dataforseo_ai_citation_items_id_seq OWNED BY demo.dataforseo_ai_citation_items.id;

CREATE TABLE demo.dataforseo_ai_citations (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    keyword text NOT NULL,
    date date NOT NULL,
    ai_overview_present boolean DEFAULT false NOT NULL,
    cited boolean DEFAULT false NOT NULL,
    competitor_domains_cited text[],
    llm_mentioned boolean,
    llm_competitor_mentioned text[]
);

COMMENT ON TABLE demo.dataforseo_ai_citations IS 'Detail-Ebene je geprueftem Keyword/Woche: ai_overview_present/cited aus dem SERP-ai_overview-Item (references[]), llm_mentioned/llm_competitor_mentioned aus der LLM-Mentions-API. Quelle fuer den aggregierten ai_visibility_index sowie fuer Agent 2 (seo_context.ai_visibility) und die Keyword-Badges in cf-review.';

CREATE SEQUENCE demo.dataforseo_ai_citations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.dataforseo_ai_citations_id_seq OWNED BY demo.dataforseo_ai_citations.id;

CREATE TABLE demo.dataforseo_backlinks_index (
    domain text NOT NULL,
    date date NOT NULL,
    sales_channel text,
    competitor_id bigint,
    rank integer,
    backlinks bigint,
    referring_domains integer,
    referring_main_domains integer,
    referring_domains_nofollow integer,
    backlinks_spam_score integer
);

COMMENT ON TABLE demo.dataforseo_backlinks_index IS 'Monatlicher Verlauf des Backlink-Profils je Domain, append-only -- Basis fuer die Trendlinie im Deep-Dive-Dashboard "DataForSEO & Sichtbarkeit". Geschrieben mit CURRENT_DATE + ON CONFLICT (domain,date) DO UPDATE (idempotent bei mehreren Laeufen im selben Monat). competitor_id ohne FK bewusst -- reine Verlaufstabelle, soll auch nach dem Loeschen eines Konkurrenten erhalten bleiben.';

CREATE TABLE demo.dataforseo_backlinks_lost (
    domain text NOT NULL,
    sales_channel text,
    domain_from text NOT NULL,
    url_from text,
    url_to text,
    anchor text,
    dofollow boolean,
    domain_from_rank integer,
    backlink_spam_score integer,
    first_seen timestamp with time zone,
    last_seen timestamp with time zone,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.dataforseo_backlinks_lost IS 'Verlorene Backlinks je eigener Domain, DataForSEO backlinks/backlinks/live status_type=lost mode=one_per_domain -- eine Zeile je verweisender Domain (fuer Outreach kontaktiert man die Domain, nicht jede Seite). Kompletter Ersatz je Domain je Lauf (DELETE+INSERT). Datenqualitaet bei demo aktuell schwach (viele Spam-Verzeichnisse) -- dofollow/domain_from_rank allein taugen nicht als Qualitaetsfilter, siehe docs/. Aufgaben-/Board-Anbindung folgt mit Issue #225.';

CREATE TABLE demo.dataforseo_backlinks_lost_index (
    domain text NOT NULL,
    date date NOT NULL,
    sales_channel text,
    new_referring_domains integer,
    lost_referring_domains integer,
    new_backlinks integer,
    lost_backlinks integer
);

COMMENT ON TABLE demo.dataforseo_backlinks_lost_index IS 'Monatlicher Neu-/Verlust-Verlauf des Backlink-Profils je eigener Domain, DataForSEO backlinks/timeseries_new_lost_summary/live. Der Endpunkt liefert IMMER die volle Historie (kein date_from moeglich); jeder Lauf upsertet alle zurueckgelieferten Monatszeilen per ON CONFLICT (domain,date) -- die Trendlinie startet damit mit Verlauf (anders als dataforseo_backlinks_index aus #208).';

CREATE TABLE demo.dataforseo_backlinks_summary (
    domain text NOT NULL,
    sales_channel text,
    competitor_id bigint,
    rank integer,
    backlinks bigint,
    referring_domains integer,
    referring_main_domains integer,
    referring_domains_nofollow integer,
    referring_main_domains_nofollow integer,
    referring_pages integer,
    referring_pages_nofollow integer,
    referring_ips integer,
    referring_subnets integer,
    backlinks_spam_score integer,
    broken_backlinks integer,
    broken_pages integer,
    first_seen timestamp with time zone,
    referring_links_types jsonb,
    referring_links_attributes jsonb,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT dataforseo_backlinks_summary_source_chk CHECK (((sales_channel IS NOT NULL) <> (competitor_id IS NOT NULL)))
);

COMMENT ON TABLE demo.dataforseo_backlinks_summary IS 'Aktuelles Backlink-Profil je Domain (eigene + getrackte Konkurrenten), DataForSEO backlinks/summary/live, monatlich. Pro Domain wird die Zeile je Lauf ersetzt (DELETE+INSERT je domain), kein History-Tracking auf Item-Ebene -- der Verlauf steckt in dataforseo_backlinks_index. rank = DataForSEOs Autoritaets-Score (Skala 0-1000, rank_scale Default). Kein natives dofollow-Feld: dofollow-Domains = referring_domains - referring_domains_nofollow.';

CREATE TABLE demo.dataforseo_competitor_keywords (
    competitor_id bigint CONSTRAINT competitor_keywords_competitor_id_not_null NOT NULL,
    keyword text CONSTRAINT competitor_keywords_keyword_not_null NOT NULL,
    url text,
    "position" integer,
    cpc numeric(8,2),
    search_volume integer,
    competition double precision,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() CONSTRAINT competitor_keywords_fetched_at_not_null NOT NULL
);

COMMENT ON TABLE demo.dataforseo_competitor_keywords IS 'Rankende Keywords je Konkurrent (dataforseo_labs/google/ranked_keywords/live, Pipeline pipelines/dataforseo/dataforseo_competitors.py, Issue #155). Kompletter Ersatz je Konkurrent bei jedem Lauf (DELETE+INSERT), kein History-Tracking wie bei dataforseo_keywords. competition ist 0.0-1.0 (DataForSEO-Skala), NICHT XOVIs alte 0-100-Skala.';

CREATE TABLE demo.dataforseo_competitor_keywords_potential (
    competitor_id bigint NOT NULL,
    keyword text NOT NULL,
    url text,
    "position" integer,
    cpc double precision,
    search_volume integer,
    competition double precision
);

CREATE TABLE demo.dataforseo_competitor_visibility_index (
    competitor_id bigint NOT NULL,
    date date NOT NULL,
    keyword_count_current integer,
    total_search_volume_current bigint,
    visibility_score_current double precision,
    keyword_count_potential integer,
    total_search_volume_potential bigint,
    visibility_score_potential double precision,
    new_keyword_count integer,
    dataforseo_etv double precision,
    formula_version smallint DEFAULT 1 NOT NULL
);

COMMENT ON TABLE demo.dataforseo_competitor_visibility_index IS 'Sichtbarkeitsindex je aktivem Konkurrenten, Spiegelbild von own_visibility_index. "_current" wird kostenlos aus den ohnehin abgerufenen dataforseo_competitor_keywords-Zeilen berechnet, "_potential" braucht einen zusaetzlichen woechentlichen Call (order_by=search_volume,desc). new_keyword_count = Anzahl der gegenueber dem letzten Lauf neu hinzugekommenen Keywords (Diff vor dem DELETE+INSERT in dataforseo_competitors.py). dataforseo_etv ist ein zusaetzlicher, guenstiger domain_rank_overview/live-Call, unabhaengig von der Keyword-Sortierung.';

CREATE TABLE demo.dataforseo_keyword_gap_index (
    sales_channel text NOT NULL,
    date date NOT NULL,
    gap_count_top10 integer NOT NULL,
    gap_count_top20 integer NOT NULL,
    gap_count_top50 integer NOT NULL,
    gap_count_all integer NOT NULL
);

COMMENT ON TABLE demo.dataforseo_keyword_gap_index IS 'Woechentlicher Verlauf der Luecken-Anzahl je Sales-Channel und Konkurrenz-Positions-Schwelle, append-only -- Basis fuer das Grafana-Trendpanel im Deep-Dive-Dashboard "DataForSEO & Sichtbarkeit". gap_count_all zaehlt alle Zeilen aus dataforseo_keyword_gaps unabhaengig von competitor_position (auch NULL).';

CREATE TABLE demo.dataforseo_keyword_gaps (
    sales_channel text NOT NULL,
    keyword text NOT NULL,
    competitor_id bigint NOT NULL,
    competitor_position integer,
    competitor_url text,
    search_volume integer,
    competition double precision,
    cpc numeric(8,2),
    detected_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.dataforseo_keyword_gaps IS 'Keywords, fuer die ein Konkurrent rankt (dataforseo_competitor_keywords), die eigene Domain in dataforseo_keywords aber NIE gelistet ist -- reine SQL-Auswertung bereits vorhandener woechentlicher Daten, kein zusaetzlicher DataForSEO-Call. Reproduziert/persistiert dieselbe "also_own"-Logik wie routes_dataforseo.py::admin_dataforseo_keywords() bzw. db.get_own_keyword_set() -- "eigene Domain hat dieses Keyword IRGENDWANN, nicht zwingend AKTUELL". Komplettes Ersetzen je Lauf (DELETE+INSERT), kein History-Tracking auf Item-Ebene, analog dataforseo_competitor_keywords.';

CREATE TABLE demo.dataforseo_keyword_ideas (
    sales_channel text NOT NULL,
    keyword text NOT NULL,
    search_volume integer,
    competition double precision,
    cpc numeric(8,2),
    keyword_difficulty integer,
    idea_method text NOT NULL,
    seed_source text NOT NULL,
    seed_keyword text,
    depth smallint,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT dataforseo_keyword_ideas_idea_method_check CHECK ((idea_method = ANY (ARRAY['closely_variants'::text, 'related'::text]))),
    CONSTRAINT dataforseo_keyword_ideas_seed_source_check CHECK ((seed_source = ANY (ARRAY['top_keyword'::text, 'term_context'::text])))
);

COMMENT ON TABLE demo.dataforseo_keyword_ideas IS 'Keyword-Ideen fuer neue Inhalte -- Keywords, fuer die die Domain aktuell nicht rankt. Monatlicher Snapshot, kompletter Ersatz je Sales-Channel je Lauf (DELETE+INSERT). idea_method: closely_variants (keyword_ideas-API, Multi-Seed, kein seed_keyword) oder related (related_keywords-API, ein Call je Seed, mit seed_keyword + depth). seed_source: aus welchem Seed-Pool (Top-Keyword der Domain vs. kuratierter cf_term_context-Begriff). Reine Explorationsdaten -- kein Opportunity-Typ, keine Aufgaben.';

COMMENT ON COLUMN demo.dataforseo_keyword_ideas.keyword_difficulty IS 'DataForSEO-Schaetzwert 0-100. 0 bedeutet haeufig "unbekannt/keine Daten", nicht "trivial".';

CREATE TABLE demo.dataforseo_keywords (
    id bigint NOT NULL,
    keyword text NOT NULL,
    sales_channel text NOT NULL,
    url text,
    "position" integer,
    previous_position integer,
    is_new boolean,
    is_up boolean,
    is_down boolean,
    search_volume integer,
    competition double precision,
    keyword_difficulty integer,
    cpc numeric(8,2),
    date date NOT NULL,
    search_intent text,
    etv double precision,
    serp_item_types jsonb,
    monthly_searches jsonb,
    serp_title text,
    serp_snippet text,
    CONSTRAINT dataforseo_keywords_search_intent_check CHECK ((search_intent = ANY (ARRAY['informational'::text, 'navigational'::text, 'commercial'::text, 'transactional'::text])))
);

COMMENT ON TABLE demo.dataforseo_keywords IS 'Woechentliche DataForSEO-Keyword-Rankings fuer die eigenen Domains. competition ist 0.0-1.0 (DataForSEO-Skala), NICHT XOVIs alte 0-100-Skala.';

COMMENT ON COLUMN demo.dataforseo_keywords.search_intent IS 'Suchintention aus ranked_keywords (search_intent_info.main_intent), seit Issue #367. NULL = nicht klassifiziert.';

COMMENT ON COLUMN demo.dataforseo_keywords.etv IS 'Geschaetzter monatlicher Traffic der eigenen URL fuer dieses Keyword (ranked_keywords, serp_item.etv).';

COMMENT ON COLUMN demo.dataforseo_keywords.serp_item_types IS 'SERP-Elemente zum Keyword, z. B. ai_overview, people_also_ask, video (serp_info.serp_item_types).';

COMMENT ON COLUMN demo.dataforseo_keywords.monthly_searches IS 'Suchvolumen der letzten 12 Monate als Liste {year, month, search_volume} (keyword_info.monthly_searches).';

COMMENT ON COLUMN demo.dataforseo_keywords.serp_title IS 'Titel, mit dem die eigene URL in Google erscheint (serp_item.title).';

COMMENT ON COLUMN demo.dataforseo_keywords.serp_snippet IS 'Snippet, mit dem die eigene URL in Google erscheint (serp_item.description).';

CREATE SEQUENCE demo.dataforseo_keywords_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.dataforseo_keywords_id_seq OWNED BY demo.dataforseo_keywords.id;

CREATE TABLE demo.dataforseo_keywords_potential (
    sales_channel text NOT NULL,
    keyword text NOT NULL,
    url text,
    "position" integer,
    search_volume integer,
    competition double precision,
    cpc double precision,
    keyword_difficulty integer,
    date date NOT NULL
);

CREATE TABLE demo.dataforseo_own_domains (
    sales_channel text CONSTRAINT xovi_own_domains_sales_channel_not_null NOT NULL,
    urlpattern text CONSTRAINT xovi_own_domains_urlpattern_not_null NOT NULL,
    sengine text CONSTRAINT xovi_own_domains_sengine_not_null NOT NULL,
    keyword_limit integer DEFAULT 300 CONSTRAINT xovi_own_domains_keyword_limit_not_null NOT NULL,
    active boolean DEFAULT true CONSTRAINT xovi_own_domains_active_not_null NOT NULL,
    updated_at timestamp with time zone DEFAULT now() CONSTRAINT xovi_own_domains_updated_at_not_null NOT NULL,
    ai_keyword_limit integer DEFAULT 20 NOT NULL,
    keyword_ideas_limit integer DEFAULT 20 NOT NULL
);

COMMENT ON TABLE demo.dataforseo_own_domains IS 'Konfiguration fuer pipelines/dataforseo/dataforseo_keywords.py - editierbar in cf-review /admin/dataforseo. keyword_limit ist ein echter Gesamt-Deckel (dataforseo_client.py::capped_limit()), keine Pagination-Seitengroesse.';

COMMENT ON COLUMN demo.dataforseo_own_domains.ai_keyword_limit IS 'Wie viele der Top-Keywords (aus dataforseo_keywords, kein zusaetzlicher Discovery-Call) pro Sales-Channel/Woche fuer die LLM-Mentions-API geprueft werden. Kostenrelevant ($0,10/Request + $0,001/Zeile) -- editierbar in cf-review /admin/dataforseo, gleiches Formular wie keyword_limit. Der guenstigere SERP-ai_overview-Check laeuft unabhaengig davon breiter (reitet auf keyword_limit mit).';

COMMENT ON COLUMN demo.dataforseo_own_domains.keyword_ideas_limit IS 'Wie viele der Top-Keywords (nach Suchvolumen, aus dataforseo_keywords -- kein zusaetzlicher Discovery-Call) je Sales-Channel als Seeds fuer die Keyword-Ideen-APIs verwendet werden. Kostenrelevant: related_keywords rechnet pro Seed ab (~$0,0156/Call). Editierbar in cf-review /admin/dataforseo, gleiches Formular wie keyword_limit / ai_keyword_limit. Hard-Cap 40 im Pipeline-Code.';

CREATE TABLE demo.google_ads_campaign_geo (
    campaign_id bigint NOT NULL,
    campaign_name text NOT NULL,
    sales_channel text NOT NULL,
    geo_target_ids bigint[] DEFAULT '{}'::bigint[] NOT NULL,
    resolved_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.google_ads_campaign_geo IS 'Kampagne -> Markt-Zuordnung aus der Google-Ads-Standortausrichtung. sales_channel = ''de''/''at''/''ch'' bei genau einem passenden Geo-Target, sonst ''all'' (mehrere oder keine der de/at/ch-Ziele). geo_target_ids haelt die rohen geoTargetConstant-IDs fuer Nachvollziehbarkeit/Debugging.';

CREATE TABLE demo.google_ads_campaigns (
    sales_channel text NOT NULL,
    campaign_id bigint NOT NULL,
    campaign_name text NOT NULL,
    status text,
    channel_type text,
    impressions bigint,
    clicks bigint,
    cost numeric(12,2),
    conversions numeric(12,2),
    conversions_value numeric(14,2),
    date date NOT NULL,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.google_ads_campaigns IS 'Woechentlich aktualisierte Google-Ads-Kampagnen-Performance je Tag, rollierendes 90-Tage-Fenster. cost = metrics.cost_micros / 1e6 (Kontowaehrung, hier EUR). sales_channel aus google_ads_campaign_geo, nicht redundant hier aufgeloest.';

CREATE TABLE demo.google_ads_keywords (
    sales_channel text NOT NULL,
    campaign_id bigint NOT NULL,
    ad_group_id bigint NOT NULL,
    criterion_id bigint NOT NULL,
    keyword_text text NOT NULL,
    match_type text,
    impressions bigint,
    clicks bigint,
    cost numeric(12,2),
    conversions numeric(12,2),
    conversions_value numeric(14,2),
    quality_score smallint,
    date date NOT NULL,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.google_ads_keywords IS 'Woechentlich aktualisierte Google-Ads-Keyword-Performance je Tag, rollierendes 90-Tage-Fenster. quality_score kann NULL sein (Google liefert ihn nicht immer). keyword_text dient als Join-Schluessel zu dataforseo_keywords.keyword fuer das Paid/Organik-Overlap-Signal (case-insensitive, siehe View unten).';

CREATE VIEW demo.google_ads_paid_organic_overlap AS
 WITH paid_30d AS (
         SELECT google_ads_keywords.sales_channel,
            google_ads_keywords.keyword_text,
            sum(google_ads_keywords.cost) AS paid_cost_30d,
            sum(google_ads_keywords.clicks) AS paid_clicks_30d
           FROM demo.google_ads_keywords
          WHERE (google_ads_keywords.date >= (CURRENT_DATE - 30))
          GROUP BY google_ads_keywords.sales_channel, google_ads_keywords.keyword_text
        ), organic_latest AS (
         SELECT DISTINCT ON (dataforseo_keywords.sales_channel, (lower(dataforseo_keywords.keyword))) dataforseo_keywords.sales_channel,
            dataforseo_keywords.keyword,
            dataforseo_keywords."position" AS organic_position,
            dataforseo_keywords.url AS organic_url
           FROM demo.dataforseo_keywords
          ORDER BY dataforseo_keywords.sales_channel, (lower(dataforseo_keywords.keyword)), dataforseo_keywords.date DESC
        )
 SELECT p.sales_channel,
    p.keyword_text,
    p.paid_cost_30d,
    p.paid_clicks_30d,
    o.organic_position,
    o.organic_url,
        CASE
            WHEN ((o.organic_position IS NOT NULL) AND (o.organic_position <= 5)) THEN 'ranke_organisch_gut'::text
            WHEN ((o.organic_position IS NULL) OR (o.organic_position > 20)) THEN 'organische_luecke'::text
            ELSE 'grenzbereich'::text
        END AS signal
   FROM (paid_30d p
     LEFT JOIN organic_latest o ON (((o.sales_channel = p.sales_channel) AND (lower(o.keyword) = lower(p.keyword_text)))));

COMMENT ON VIEW demo.google_ads_paid_organic_overlap IS 'Paid/Organik-Ueberschneidung je Keyword. signal: ranke_organisch_gut (Position <=5, moeglicher Budget-Kandidat -- Paid ggf. verzichtbar), organische_luecke (keine oder Position >20, Paid kompensiert eine echte organische Schwaeche), grenzbereich (Position 6-20) dazwischen. organic_position/organic_url NULL wenn das Keyword aktuell nicht in dataforseo_keywords getrackt wird.';

CREATE TABLE demo.gsc_ai_page_metrics (
    sales_channel text NOT NULL,
    date date NOT NULL,
    url text NOT NULL,
    country text NOT NULL,
    device text NOT NULL,
    impressions bigint NOT NULL,
    clicks bigint NOT NULL,
    ctr double precision
);

COMMENT ON TABLE demo.gsc_ai_page_metrics IS 'GSC-Daten zu KI-Funktionen: Klicks und Impressionen je Seite, Tag, Land und Geraet. Keine Position. Nicht zu gsc_page_metrics addieren, ob die Zahlen dort enthalten sind, sagt die API nicht.';

COMMENT ON COLUMN demo.gsc_ai_page_metrics.country IS 'Dreistelliger Laendercode in Kleinbuchstaben, wie die API ihn liefert (deu, aut, che).';

COMMENT ON COLUMN demo.gsc_ai_page_metrics.device IS 'Geraet, wie die API es liefert (in der Probe gesehen: DESKTOP, MOBILE).';

CREATE TABLE demo.gsc_page_metrics (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    url text NOT NULL,
    date date NOT NULL,
    impressions integer,
    clicks integer,
    ctr numeric(6,4),
    avg_position numeric(8,2)
);

COMMENT ON TABLE demo.gsc_page_metrics IS 'GSC Tagesmetriken je Seite (Pipeline-Import).';

CREATE SEQUENCE demo.gsc_page_metrics_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.gsc_page_metrics_id_seq OWNED BY demo.gsc_page_metrics.id;

CREATE TABLE demo.gsc_page_queries (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    url text NOT NULL,
    date date NOT NULL,
    query text NOT NULL,
    impressions integer,
    clicks integer,
    ctr double precision,
    avg_position double precision,
    rnk integer
);

COMMENT ON TABLE demo.gsc_page_queries IS 'GSC Tagesmetriken je Seite + Query (Pipeline-Import).';

CREATE SEQUENCE demo.gsc_page_queries_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.gsc_page_queries_id_seq OWNED BY demo.gsc_page_queries.id;

CREATE TABLE demo.matomo_ai_agents_overview (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    nb_visits_human integer,
    nb_actions_human integer,
    bounce_rate_human numeric,
    nb_visits_ai_agent integer,
    nb_actions_ai_agent integer,
    bounce_rate_ai_agent numeric
);

CREATE TABLE demo.matomo_ai_chatbot_requests (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    chatbot_name text NOT NULL,
    page_url text NOT NULL,
    requests integer
);

CREATE TABLE demo.matomo_ai_page_discrepancy (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    page_url text NOT NULL,
    favoured_by text NOT NULL,
    unique_human_pageviews integer,
    ai_chatbot_requests integer,
    discrepancy_score numeric,
    computed_on date NOT NULL,
    CONSTRAINT matomo_ai_page_discrepancy_favoured_by_check CHECK ((favoured_by = ANY (ARRAY['human'::text, 'ai'::text])))
);

CREATE TABLE demo.matomo_ai_referrals (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    assistant_name text NOT NULL,
    nb_visits integer,
    nb_actions integer
);

CREATE TABLE demo.matomo_bot_tracking_overview (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    requests integer,
    acquired_visits integer,
    not_found_requests integer,
    unique_chatbots integer,
    server_error_requests integer,
    click_through_rate numeric
);

CREATE TABLE demo.matomo_goals (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    goal_id text NOT NULL,
    goal_name text,
    conversions integer,
    revenue numeric,
    conversion_rate numeric
);

COMMENT ON TABLE demo.matomo_goals IS 'Site-weite taegliche Goal-/Ecommerce-Konversionen, Matomo Goals.get ohne idGoal-Filter (liefert alle konfigurierten Goals + Ecommerce in einer Antwort). Keine Seitenzuordnung -- siehe matomo_page_conversions dafuer.';

CREATE TABLE demo.matomo_landingpages (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    page text NOT NULL,
    entry_visits integer,
    bounce_rate numeric
);

CREATE TABLE demo.matomo_page_conversions (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    url text NOT NULL,
    date date NOT NULL,
    goal_id text NOT NULL,
    conversions integer,
    revenue numeric
);

COMMENT ON TABLE demo.matomo_page_conversions IS 'Seitengenaue Goal-/Ecommerce-Konversionen, Matomo Goals.get mit segment=entryPageUrl==<url>, ein Aufruf je (URL, Goal). Bewusst NICHT fuer alle Seiten befuellt, nur fuer URLs aus content_optimizations (kostenbewusst, siehe DataForSEO-Muster in docs/).';

CREATE TABLE demo.matomo_page_metrics (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    url text NOT NULL,
    date date NOT NULL,
    visits integer,
    unique_visitors integer,
    bounce_rate numeric(5,2),
    avg_time_on_page numeric(8,2),
    exit_rate numeric(5,2)
);

COMMENT ON TABLE demo.matomo_page_metrics IS 'Matomo Seitenmetriken (Pipeline-Import, Actions.getPageUrls). bounce_rate/exit_rate als Anteil 0..1.';

CREATE SEQUENCE demo.matomo_page_metrics_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.matomo_page_metrics_id_seq OWNED BY demo.matomo_page_metrics.id;

CREATE TABLE demo.matomo_page_performance (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    avg_time_network numeric,
    avg_time_server numeric,
    avg_time_transfer numeric,
    avg_time_dom_processing numeric,
    avg_time_dom_completion numeric,
    avg_time_on_load numeric,
    avg_page_load_time numeric
);

CREATE TABLE demo.matomo_referrers (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    referrer_type text NOT NULL,
    nb_visits integer,
    nb_actions integer
);

CREATE TABLE demo.matomo_visits (
    sales_channel text NOT NULL,
    idsite integer NOT NULL,
    date date NOT NULL,
    nb_visits integer,
    nb_uniq_visitors integer,
    nb_actions integer,
    bounce_count integer,
    bounce_rate numeric,
    avg_time_on_site integer,
    actions_per_visit numeric,
    sum_visit_length integer
);

CREATE TABLE demo.own_visibility_index (
    sales_channel text NOT NULL,
    date date NOT NULL,
    keyword_count_current integer,
    total_search_volume_current bigint,
    visibility_score_current double precision,
    formula_version smallint DEFAULT 1 NOT NULL,
    dataforseo_etv double precision,
    keyword_count_potential integer,
    total_search_volume_potential bigint,
    visibility_score_potential double precision
);

COMMENT ON TABLE demo.own_visibility_index IS 'Eigener, transparenter Sichtbarkeitsindex - berechnet in pipelines/dataforseo/own_visibility_index.py aus bereits vorhandenen dataforseo_keywords-Zeilen, kein zusaetzlicher API-Call. Formel + CTR-Gewichtstabelle: docs/datamodel.md.';

COMMENT ON COLUMN demo.own_visibility_index.dataforseo_etv IS 'DataForSEOs eigene Estimated-Traffic-Value-Kennzahl (domain_rank_overview / historical_rank_overview) - reiner Vergleichswert neben dem eigenen visibility_score, siehe docs/datamodel.md.';

COMMENT ON COLUMN demo.own_visibility_index.keyword_count_potential IS 'Wie keyword_count_current, aber aus einer separaten Abfrage mit order_by=search_volume,desc -- zeigt Potential unabhaengig von aktueller Platzierung. Siehe pipelines/dataforseo/own_visibility_index.py::fetch_and_store_potential().';

COMMENT ON COLUMN demo.own_visibility_index.visibility_score_potential IS 'Wie visibility_score_current, aber auf Basis der "potential"-Keyword-Auswahl (hoechstes Suchvolumen statt aktuell bester Platzierung).';

CREATE TABLE demo.shopware_categories (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    category_id text NOT NULL,
    name text,
    url text NOT NULL,
    active boolean,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.shopware_categories IS 'Shopware Kategorie-Stammdaten inkl. kanonischer URL (Pipeline-Import, Issue #38) -- Quelle fuer cms_id-Matching bei Kategorie-Opportunities/Tasks.';

CREATE SEQUENCE demo.shopware_categories_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.shopware_categories_id_seq OWNED BY demo.shopware_categories.id;

CREATE TABLE demo.shopware_pages (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    page_product_id text NOT NULL,
    product_number text,
    name text,
    url text NOT NULL,
    active boolean,
    orders integer DEFAULT 0,
    quantity_sold integer DEFAULT 0,
    revenue_gross numeric(12,2) DEFAULT 0,
    sample_quantity integer DEFAULT 0,
    sample_ratio numeric(5,2)
);

COMMENT ON TABLE demo.shopware_pages IS 'Shopware indexierte Vater-/Einzelseiten (Pipeline-Import).';

CREATE TABLE demo.shopware_products (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    product_id text NOT NULL,
    product_number text,
    name text,
    active boolean,
    price_gross numeric(10,2),
    purchase_price_gross numeric(10,2),
    stock integer,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.shopware_products IS 'Shopware Produktstammdaten (Pipeline-Import).';

CREATE VIEW demo.shopware_page_briefing AS
 WITH gsc_agg AS (
         SELECT gsc_page_metrics.sales_channel,
            gsc_page_metrics.url,
            sum(gsc_page_metrics.impressions) AS impressions,
            sum(gsc_page_metrics.clicks) AS clicks,
                CASE
                    WHEN (sum(gsc_page_metrics.impressions) > 0) THEN round(((sum(gsc_page_metrics.clicks))::numeric / (sum(gsc_page_metrics.impressions))::numeric), 4)
                    ELSE NULL::numeric
                END AS ctr,
                CASE
                    WHEN (sum(gsc_page_metrics.impressions) > 0) THEN round((sum(((gsc_page_metrics.impressions)::numeric * gsc_page_metrics.avg_position)) / (sum(gsc_page_metrics.impressions))::numeric), 1)
                    ELSE NULL::numeric
                END AS avg_position
           FROM demo.gsc_page_metrics
          GROUP BY gsc_page_metrics.sales_channel, gsc_page_metrics.url
        )
 SELECT p.sales_channel,
    p.page_product_id,
    p.product_number,
    p.name,
    p.url,
    p.active,
    sp.price_gross,
    sp.purchase_price_gross,
    p.orders,
    p.quantity_sold,
    p.revenue_gross,
    p.sample_quantity,
    p.sample_ratio,
    c.title AS crawl_title,
    c.word_count,
    c.markdown AS current_content,
    (c.url IS NOT NULL) AS is_crawled,
    g.impressions,
    g.clicks,
    g.ctr,
    g.avg_position,
    ( SELECT string_agg(q.query, ', '::text ORDER BY q.impressions DESC) AS string_agg
           FROM demo.gsc_page_queries q
          WHERE ((q.sales_channel = p.sales_channel) AND (q.url = p.url) AND (q.rnk <= 10))) AS top_queries,
    ( SELECT string_agg(DISTINCT f.check_name, ', '::text) AS string_agg
           FROM demo.audit_findings f
          WHERE ((f.sales_channel = p.sales_channel) AND (f.url = p.url))) AS audit_findings
   FROM (((demo.shopware_pages p
     LEFT JOIN demo.shopware_products sp ON (((sp.sales_channel = p.sales_channel) AND (sp.product_id = p.page_product_id))))
     LEFT JOIN demo.crawl_pages c ON (((c.sales_channel = p.sales_channel) AND (c.url = p.url))))
     LEFT JOIN gsc_agg g ON (((g.sales_channel = p.sales_channel) AND (g.url = p.url))));

COMMENT ON VIEW demo.shopware_page_briefing IS 'Konsolidierte View: Shopware-SEO-Briefing je Seite (App + Agent 1).';

CREATE SEQUENCE demo.shopware_pages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.shopware_pages_id_seq OWNED BY demo.shopware_pages.id;

CREATE SEQUENCE demo.shopware_products_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.shopware_products_id_seq OWNED BY demo.shopware_products.id;

CREATE TABLE demo.site_broken_external_link_history (
    id bigint NOT NULL,
    date date NOT NULL,
    sales_channel text NOT NULL,
    broken_count integer NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.site_broken_external_link_history IS 'Taeglicher Schnappschuss der Anzahl bekannter kaputter externer Links, von opportunity_detector.py geschrieben -- Grundlage fuer den Trend im Grafana-Dashboard. Rueckwirkend keine Daten, waechst ab dem ersten Lauf nach dieser Migration.';

CREATE SEQUENCE demo.site_broken_external_link_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.site_broken_external_link_history_id_seq OWNED BY demo.site_broken_external_link_history.id;

CREATE TABLE demo.site_broken_external_links (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    source_url text NOT NULL,
    target_url text NOT NULL,
    target_status integer,
    anchor_text text,
    crawled_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.site_broken_external_links IS 'Kaputte EXTERNE Links, aus dem woechentlichen LibreCrawl-Lauf (export_data-Feld links_detailed, target_status >= 400 oder null bei crawlExternalLinks=true). Interne kaputte Links werden NICHT hier gefuehrt -- die sind bereits ueber site_pages als Whitelist abgedeckt (agents/agent4/checks.py Punkt 10). write_disposition="replace" pro Sales-Channel bei jedem Sitecrawl-Lauf, kein Fallback auf alte Werte noetig (anders als beim Canonical-Fallback aus Issue #116: ein leerer Lauf bedeutet hier einfach "aktuell keine bekannten kaputten externen Links", kein Risiko einer Fehlausloesung).';

COMMENT ON COLUMN demo.site_broken_external_links.target_status IS 'HTTP-Statuscode des externen Linkziels laut letztem LibreCrawl-Lauf, NULL wenn nicht erreichbar (Timeout/DNS-Fehler statt eines HTTP-Codes).';

CREATE SEQUENCE demo.site_broken_external_links_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.site_broken_external_links_id_seq OWNED BY demo.site_broken_external_links.id;

CREATE TABLE demo.site_content_positions (
    sales_channel text NOT NULL,
    url text NOT NULL,
    page_type text NOT NULL,
    viewport text NOT NULL,
    element text NOT NULL,
    y_position integer,
    page_height integer,
    viewport_height integer,
    measured_on date NOT NULL,
    CONSTRAINT site_content_positions_viewport_check CHECK ((viewport = ANY (ARRAY['desktop'::text, 'mobile'::text])))
);

COMMENT ON TABLE demo.site_content_positions IS 'Content-Hierarchie: vertikale Position wichtiger Elemente auf der gerenderten Seite, je Messtag. Eine Zeile je URL, Viewport und Element.';

COMMENT ON COLUMN demo.site_content_positions.element IS 'h1, first_paragraph, price, buy_button, faq oder listing. Welche je Seitentyp erwartet werden, steht in content_position.py (EXPECTED_ELEMENTS).';

COMMENT ON COLUMN demo.site_content_positions.y_position IS 'Abstand der Oberkante des Elements vom Seitenanfang in CSS-Pixeln. NULL: das Element wurde auf der gemessenen Seite nicht gefunden (anders als "nicht gemessen", dann gibt es gar keine Zeile).';

COMMENT ON COLUMN demo.site_content_positions.page_height IS 'Gesamthoehe der gerenderten Seite in CSS-Pixeln.';

COMMENT ON COLUMN demo.site_content_positions.viewport_height IS 'Hoehe des Fensters bei der Messung (Desktop 768, Mobil 731), also die Grenze der ersten Bildschirmseite.';

CREATE TABLE demo.site_crawl_runs (
    sales_channel text NOT NULL,
    last_attempt_at timestamp with time zone NOT NULL,
    last_success_at timestamp with time zone,
    last_status text NOT NULL,
    spider_seconds integer,
    pages integer,
    message text
);

COMMENT ON TABLE demo.site_crawl_runs IS 'Ergebnis des letzten Sitecrawls je Markt: ob der Screaming-Frog-Lauf funktioniert hat und wann zuletzt. Grundlage fuer den Hinweis auf der Seite Crawl-Export.';

COMMENT ON COLUMN demo.site_crawl_runs.last_success_at IS 'Letzter Lauf mit last_status = ok. Bleibt bei einem Fehlschlag stehen: die Seitenfakten und Meldungen stammen dann aus diesem Lauf.';

COMMENT ON COLUMN demo.site_crawl_runs.last_status IS 'ok, timeout, error (Exit-Code oder Auswertung), no_export (kein internal_all.csv), licence (Lizenzwerte fehlen), no_sitemap (Sitemap nicht ladbar, z. B. Wartungsmodus).';

CREATE TABLE demo.site_filter_url_history (
    id bigint NOT NULL,
    date date NOT NULL,
    sales_channel text NOT NULL,
    sitecrawl_total integer DEFAULT 0 NOT NULL,
    sitecrawl_filter_count integer DEFAULT 0 NOT NULL,
    gsc_total integer DEFAULT 0 NOT NULL,
    gsc_filter_count integer DEFAULT 0 NOT NULL,
    gsc_filter_also_crawled integer DEFAULT 0 NOT NULL
);

COMMENT ON TABLE demo.site_filter_url_history IS 'Taeglicher Schnappschuss: Anzahl Query-Parameter-URLs (heuristisch: URL enthaelt "?") im eigenen Sitecrawl-Snapshot (site_pages) UND in Googles bekannten/indexierten URLs (gsc_page_metrics, 28-Tage-Fenster), je Sales-Channel. Grundlage fuer das Crawl-Budget-Trendpanel im Grafana-Dashboard "Shopware & technisches SEO".';

COMMENT ON COLUMN demo.site_filter_url_history.sitecrawl_total IS 'Gesamtzahl Seiten im letzten Sitecrawl-Snapshot (site_pages) je Sales-Channel.';

COMMENT ON COLUMN demo.site_filter_url_history.sitecrawl_filter_count IS 'Davon URLs mit Query-String ("?") -- erwartungsgemaess nahe 0, da Shopwares Filter-Widget rein per AJAX arbeitet (keine echten <a href>-Filter-Links).';

COMMENT ON COLUMN demo.site_filter_url_history.gsc_total IS 'Gesamtzahl eindeutiger von Google bekannter URLs (gsc_page_metrics, letzte 28 Tage) je Sales-Channel -- unabhaengig vom eigenen Sitecrawl.';

COMMENT ON COLUMN demo.site_filter_url_history.gsc_filter_count IS 'Davon URLs mit Query-String ("?") -- die eigentlich interessante Zahl: kennt/indexiert Google Filter-/Parameter-URLs, obwohl unser eigener Crawl keine findet?';

COMMENT ON COLUMN demo.site_filter_url_history.gsc_filter_also_crawled IS 'Davon (gsc_filter_count) auch im eigenen Sitecrawl-Snapshot gefunden -- reiner Cross-Check, kein eigenstaendiges Signal.';

CREATE SEQUENCE demo.site_filter_url_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.site_filter_url_history_id_seq OWNED BY demo.site_filter_url_history.id;

CREATE TABLE demo.site_internal_links (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    source_url text NOT NULL,
    target_url text NOT NULL,
    anchor_text text,
    crawled_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.site_internal_links IS 'Woechentlicher Sitecrawl: interne ausgehende Links (Quelle -> Ziel, Anchor-Text) je Sales-Channel. Voller Snapshot pro Lauf, keine Historie. Grundlage fuer Orphan-Page-Erkennung (pipelines/opportunity_detector).';

CREATE SEQUENCE demo.site_internal_links_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.site_internal_links_id_seq OWNED BY demo.site_internal_links.id;

CREATE TABLE demo.site_orphan_history (
    id bigint NOT NULL,
    date date NOT NULL,
    sales_channel text NOT NULL,
    orphan_total integer NOT NULL,
    orphan_actionable integer NOT NULL,
    orphan_gsc_known integer NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo.site_orphan_history IS 'Taeglicher Schnappschuss der verwaisten-Seiten-Zahlen, von opportunity_detector.py geschrieben -- Grundlage fuer den Trend im Grafana-Dashboard "Verwaiste Seiten". Rueckwirkend keine Daten, waechst ab dem ersten Lauf nach dieser Migration.';

CREATE SEQUENCE demo.site_orphan_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.site_orphan_history_id_seq OWNED BY demo.site_orphan_history.id;

CREATE TABLE demo.site_pages (
    id bigint NOT NULL,
    sales_channel text NOT NULL,
    url text NOT NULL,
    title text,
    headings jsonb,
    word_count integer,
    crawled_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    canonical_url text,
    meta_keywords text,
    meta_description text,
    status_code bigint,
    indexable boolean,
    crawl_depth bigint,
    unique_inlinks bigint,
    h1 text,
    page_type text,
    sd_types text,
    sd_errors bigint,
    sd_warnings bigint,
    sd_rich_errors bigint,
    sd_rich_warnings bigint,
    sd_features text
);

COMMENT ON TABLE demo.site_pages IS 'Woechentlicher Sitecrawl: alle Seiten aus der Sitemap je Sales-Channel. Voller Snapshot pro Lauf, keine Historie.';

COMMENT ON COLUMN demo.site_pages.headings IS 'Alle Ueberschriften H1-H6 der Seite, gleiche Form wie agent1/crawler.py: [{"level":"h1","text":"..."}, ...].';

COMMENT ON COLUMN demo.site_pages.canonical_url IS 'Canonical-Tag der Seite, per LibreCrawl erfasst -- Issue #116: nur Seiten ohne Canonical oder mit self-referencing Canonical werden als orphan_page-Opportunity generiert, alle anderen bleiben nur im Grafana-Dashboard sichtbar.';

COMMENT ON COLUMN demo.site_pages.meta_keywords IS 'Roher Inhalt von <meta name="keywords"> der Seite, falls vorhanden. Unveraendert als String gespeichert, Matching in get_internal_link_candidates() per ILIKE-Substring, kein Array-Split.';

COMMENT ON COLUMN demo.site_pages.meta_description IS 'Roher Inhalt von <meta name="description"> der Seite, falls vorhanden. Aktuell nur zu Referenzzwecken gespeichert, noch keine aktive Matching-Nutzung.';

COMMENT ON COLUMN demo.site_pages.status_code IS 'HTTP-Statuscode laut Screaming Frog (NULL: nicht im Export oder keine Antwort).';

COMMENT ON COLUMN demo.site_pages.indexable IS 'Spalte "Indexability" des Exports: true = Indexable (NULL: nicht im Export).';

COMMENT ON COLUMN demo.site_pages.crawl_depth IS 'Klicktiefe ab Startseite laut Screaming Frog. NULL bei Seiten ohne internen Link (nur in der Sitemap).';

COMMENT ON COLUMN demo.site_pages.unique_inlinks IS 'Anzahl eindeutiger interner Seiten, die auf diese Seite verlinken (Spalte "Unique Inlinks").';

COMMENT ON COLUMN demo.site_pages.h1 IS 'Erste H1 der Seite laut Screaming Frog.';

COMMENT ON COLUMN demo.site_pages.page_type IS 'Seitentyp laut Screaming-Frog-Segment: Startseite, Produkt, Kategorie, Glossar, Blog-Beitrag, Blog-Startseite. NULL: kein Segment (z. B. Weiterleitung, Konto, Warenkorb).';

COMMENT ON COLUMN demo.site_pages.sd_types IS 'Schema.org-Typen der Seite, alphabetisch, kommagetrennt (z. B. "BreadcrumbList, Product"). NULL: keine strukturierten Daten gefunden.';

COMMENT ON COLUMN demo.site_pages.sd_errors IS 'Fehler der Schema.org-Validierung (Spider). NULL: keine strukturierten Daten.';

COMMENT ON COLUMN demo.site_pages.sd_warnings IS 'Warnungen der Schema.org-Validierung (Spider). NULL: keine strukturierten Daten.';

COMMENT ON COLUMN demo.site_pages.sd_rich_errors IS 'Fehler gegen die Google-Rich-Result-Anforderungen (Spider). NULL: keine strukturierten Daten.';

COMMENT ON COLUMN demo.site_pages.sd_rich_warnings IS 'Warnungen gegen die Google-Rich-Result-Anforderungen (Spider). NULL: keine strukturierten Daten.';

COMMENT ON COLUMN demo.site_pages.sd_features IS 'Von Google erkannte Rich-Result-Funktionen (z. B. "Google Breadcrumb, Google Carousel"), kommagetrennt.';

CREATE SEQUENCE demo.site_pages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo.site_pages_id_seq OWNED BY demo.site_pages.id;

CREATE TABLE demo.site_sd_issues (
    sales_channel text NOT NULL,
    url text NOT NULL,
    severity text NOT NULL,
    validation_type text,
    problem text NOT NULL,
    occurrences bigint DEFAULT 1 NOT NULL
);

COMMENT ON TABLE demo.site_sd_issues IS 'Meldungen der Validierung strukturierter Daten aus dem Screaming-Frog-Crawl (Berichte "Validation Errors/Warnings"), eine Zeile je URL, Schweregrad, Funktion und Meldung. Ersetzt je Markt nach einem funktionierenden Spider-Lauf, ein fehlgeschlagener Lauf laesst den alten Stand stehen.';

COMMENT ON COLUMN demo.site_sd_issues.severity IS 'Fehler oder Warnung (deutsch, vom Parser vereinheitlicht). Ein unbekannter Wert des Spiders bleibt unveraendert.';

COMMENT ON COLUMN demo.site_sd_issues.validation_type IS 'Funktion bzw. Regelwerk der Pruefung, wie der Spider sie nennt (z. B. Google Product Merchant Listings, Schema.org).';

COMMENT ON COLUMN demo.site_sd_issues.occurrences IS 'Anzahl der Knoten im JSON-LD der Seite, an denen die Meldung auftrat (eine Variante mit vielen Angeboten zaehlt mehrfach).';

CREATE TABLE demo_cf.agent_errors (
    id bigint NOT NULL,
    task_id bigint,
    draft_id bigint,
    agent text NOT NULL,
    error_message text,
    traceback text,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo_cf.agent_errors IS 'Fehler-Logging fuer Agenten bei Fehlern im cf-review oder n8n.';

CREATE SEQUENCE demo_cf.agent_errors_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.agent_errors_id_seq OWNED BY demo_cf.agent_errors.id;

CREATE TABLE demo_cf.cf_agent_runs (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    agent text NOT NULL,
    status text DEFAULT 'running'::text NOT NULL,
    started_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    finished_at timestamp with time zone,
    duration_seconds double precision,
    error_message text,
    CONSTRAINT cf_agent_runs_agent_check CHECK ((agent = ANY (ARRAY['agent1'::text, 'agent2'::text, 'agent3'::text, 'agent4'::text, 'agent5'::text]))),
    CONSTRAINT cf_agent_runs_status_check CHECK ((status = ANY (ARRAY['running'::text, 'success'::text, 'error'::text])))
);

COMMENT ON TABLE demo_cf.cf_agent_runs IS 'Pro-Task-Agentenlauf-Status (laeuft/erfolgreich/fehlgeschlagen + Dauer) fuer die Tab-Icons auf der Aufgaben-Detailseite in cf-review.';

CREATE SEQUENCE demo_cf.cf_agent_runs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.cf_agent_runs_id_seq OWNED BY demo_cf.cf_agent_runs.id;

CREATE TABLE demo_cf.cf_category_data (
    id bigint NOT NULL,
    tenant text DEFAULT 'demo'::text NOT NULL,
    category_id text NOT NULL,
    sales_channel text NOT NULL,
    missing_data_hints text,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

CREATE SEQUENCE demo_cf.cf_category_data_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.cf_category_data_id_seq OWNED BY demo_cf.cf_category_data.id;

CREATE TABLE demo_cf.cf_competitor_urls (
    id bigint NOT NULL,
    tenant text NOT NULL,
    cms_type text NOT NULL,
    cms_id text NOT NULL,
    url text NOT NULL,
    label text,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    sales_channel text DEFAULT 'all'::text NOT NULL
);

COMMENT ON TABLE demo_cf.cf_competitor_urls IS 'Manuell kuratierte Konkurrenz-URLs pro Produkt/Kategorie -- Grundlage fuer Agent 2s Gewichtung gegen die XOVI-SERP-Ergebnisse.';

COMMENT ON COLUMN demo_cf.cf_competitor_urls.sales_channel IS '''all'' = gilt fuer alle Maerkte dieser Kategorie/dieses Produkts, sonst nur fuer diesen Sales-Channel (Nachtrag zu Issue #109, UX-Feedback 2026-07-13).';

CREATE SEQUENCE demo_cf.cf_competitor_urls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.cf_competitor_urls_id_seq OWNED BY demo_cf.cf_competitor_urls.id;

CREATE TABLE demo_cf.cf_crawl_selectors (
    content_type text NOT NULL,
    container_selector text NOT NULL,
    label text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo_cf.cf_crawl_selectors IS 'Content-Container-Selektor pro content_type fuer Agent 1: nur der redaktionell editierbare Bereich wird gecrawlt, nicht Produktgrid/Cross-Selling/Footer/Blog-Teaser. Fallback auf den globalen main.content-main-Selektor falls fuer einen content_type kein Eintrag existiert (z. B. shopware_blog, noch nicht geseedet).';

COMMENT ON COLUMN demo_cf.cf_crawl_selectors.container_selector IS 'CSS-Selektor (ggf. mit Komma kombiniert), direkt an BeautifulSoup.select() uebergeben.';

CREATE TABLE demo_cf.cf_locale_map (
    locale text NOT NULL,
    sw_language_id text,
    sulu_locale text,
    label text DEFAULT ''::text NOT NULL,
    sulu_webspace_key text
);

COMMENT ON TABLE demo_cf.cf_locale_map IS 'Mapping: locale (de-DE etc.) -> Shopware-Sprach-UUID + Sulu-Locale. Pflegen wenn Shopware-UUIDs bekannt.';

COMMENT ON COLUMN demo_cf.cf_locale_map.sw_language_id IS 'Shopware-Sprach-UUID. Wird per Agent-5-Endpoint POST /languages/sync aus der Admin-API uebernommen (Abgleich ueber locale.code, Issue #284) -- beim Speichern der Shopware-Zugangsdaten automatisch, zusaetzlich per Button in der Mandanten-UI.';

COMMENT ON COLUMN demo_cf.cf_locale_map.sulu_locale IS 'Sulu-CMS-Locale (z.B. de, de_AT, de_CH, en).';

COMMENT ON COLUMN demo_cf.cf_locale_map.sulu_webspace_key IS 'Sulu-Webspace-Key pro Markt (ein Webspace pro Locale, siehe docs/locale-mapping.md) -- NULL bis eine echte Produktiv-Sulu-Instanz existiert und die Webspaces real angelegt sind.';

CREATE TABLE demo_cf.cf_product_data (
    id bigint NOT NULL,
    tenant text DEFAULT 'demo'::text NOT NULL,
    product_id text NOT NULL,
    sales_channel text NOT NULL,
    image_urls text[] DEFAULT '{}'::text[] NOT NULL,
    pdf_paths text[] DEFAULT '{}'::text[] NOT NULL,
    notes text,
    missing_data_hints text,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

CREATE SEQUENCE demo_cf.cf_product_data_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.cf_product_data_id_seq OWNED BY demo_cf.cf_product_data.id;

CREATE TABLE demo_cf.cf_seo_opportunities (
    id bigint NOT NULL,
    tenant text DEFAULT 'demo'::text NOT NULL,
    locale text DEFAULT 'de-DE'::text NOT NULL,
    opportunity_type text NOT NULL,
    url text NOT NULL,
    keyword text,
    avg_position numeric(8,2),
    impressions integer DEFAULT 0,
    ctr numeric(6,4),
    source_date date,
    optimization_goal text,
    status text DEFAULT 'new'::text NOT NULL,
    task_id bigint,
    notes text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone,
    cms_id text,
    priority text,
    priority_score smallint,
    last_detected_at timestamp with time zone,
    resolved_at timestamp with time zone,
    missed_runs smallint DEFAULT 0 NOT NULL,
    checked_source_date date,
    CONSTRAINT cf_seo_opportunities_locale_check CHECK ((locale = ANY (ARRAY['de-DE'::text, 'de-AT'::text, 'de-CH'::text, 'en-INT'::text, 'fr-FR'::text]))),
    CONSTRAINT cf_seo_opportunities_opportunity_type_check CHECK ((opportunity_type = ANY (ARRAY['striking_distance'::text, 'ctr_leak'::text, 'cannibalization'::text, 'new_content'::text, 'blog_decline'::text, 'blog_outdated'::text, 'orphan_page'::text, 'informational_gap'::text, 'broken_link'::text, 'ai_citation_gap'::text, 'competitor_keyword_gap'::text, 'ai_visibility_gap'::text]))),
    CONSTRAINT cf_seo_opportunities_priority_check CHECK ((priority = ANY (ARRAY['high'::text, 'medium'::text, 'low'::text]))),
    CONSTRAINT cf_seo_opportunities_priority_score_check CHECK (((priority_score >= 0) AND (priority_score <= 100))),
    CONSTRAINT cf_seo_opportunities_status_check CHECK ((status = ANY (ARRAY['new'::text, 'accepted'::text, 'ignored'::text, 'resolved'::text])))
);

COMMENT ON TABLE demo_cf.cf_seo_opportunities IS 'SEO-Opportunities aus DWH-Analyse (striking_distance, ctr_leak etc.) oder manuell. Eine Zeile pro URL x keyword x opportunity_type x locale.';

COMMENT ON COLUMN demo_cf.cf_seo_opportunities.opportunity_type IS 'striking_distance | ctr_leak | cannibalization | new_content | blog_decline | blog_outdated | orphan_page | informational_gap | broken_link | ai_citation_gap | competitor_keyword_gap | ai_visibility_gap';

COMMENT ON COLUMN demo_cf.cf_seo_opportunities.status IS 'new (default) | accepted (als Aufgabe uebernommen) | ignored (bewusst uebersprungen)';

COMMENT ON COLUMN demo_cf.cf_seo_opportunities.cms_id IS 'Shopware-UUID (product/category) fuer zuverlaessiges AT/CH-Matching via market_derive';

COMMENT ON COLUMN demo_cf.cf_seo_opportunities.priority IS 'Optionale Prio-Stufe. Aktuell nur von opportunity_type=competitor_keyword_gap gesetzt, sonst NULL. Regel (hoechste zutreffende Stufe gewinnt): high = Konkurrent in Top-10; medium = Suchvolumen >= 250 (Konkurrent Pos 11-20); low = Rest (Top-20, Vol 100-249). Wird beim Annehmen einer Opportunity in cf_tasks.priority vorbelegt.';

COMMENT ON COLUMN demo_cf.cf_seo_opportunities.priority_score IS 'Einheitlicher 0-100-Score ueber alle Opportunity-Typen, berechnet in opportunity_detector.py als impact (0-60, log-skalierte Volumengroesse je Typ) + severity (0-40, typ-spezifisches Schweregrad-Signal) + kd_bonus (0-10, nur bei Typen mit echtem Ziel-Keyword und bekannter DataForSEO keyword_difficulty). Formel + Konstanten: docs/datamodel.md -> cf_seo_opportunities. Ergaenzt, ersetzt NICHT die bestehende qualitative priority-Spalte (Migration 73).';

COMMENT ON COLUMN demo_cf.cf_seo_opportunities.missed_runs IS 'Issue #380: neue Datenstaende der Quelle in Folge, in denen die Opportunity fehlte. Ab 2 wird sie resolved.';

COMMENT ON COLUMN demo_cf.cf_seo_opportunities.checked_source_date IS 'Issue #380: Datenstand der Quelle bei der letzten Pruefung. Nur ein neuerer Stand zaehlt als weiterer Lauf.';

CREATE SEQUENCE demo_cf.cf_seo_opportunities_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.cf_seo_opportunities_id_seq OWNED BY demo_cf.cf_seo_opportunities.id;

CREATE TABLE demo_cf.cf_task_status_history (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    old_status text,
    new_status text NOT NULL,
    changed_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE demo_cf.cf_task_status_history IS 'Statusverlauf einer Aufgabe, per Trigger auf cf_tasks befuellt.';

CREATE SEQUENCE demo_cf.cf_task_status_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.cf_task_status_history_id_seq OWNED BY demo_cf.cf_task_status_history.id;

CREATE TABLE demo_cf.cf_tasks (
    id bigint NOT NULL,
    tenant text DEFAULT 'demo'::text NOT NULL,
    cms_type text NOT NULL,
    task_type text,
    url text,
    cms_id text,
    product_number text,
    title text,
    locale text DEFAULT 'de-DE'::text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    priority text DEFAULT 'medium'::text NOT NULL,
    briefing_data jsonb,
    seo_research_data jsonb,
    create_social_posts boolean DEFAULT false NOT NULL,
    custom_prompt text,
    locale_source text,
    opportunity_id bigint,
    notes text DEFAULT ''::text NOT NULL,
    qa_notes text,
    created_by text,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone,
    published_at timestamp with time zone,
    deleted_at timestamp with time zone,
    qa_retry_count integer DEFAULT 0 NOT NULL,
    impact_summary text,
    analyze_competitors boolean DEFAULT false NOT NULL,
    erlebniswelt text,
    target_erlebniswelt text,
    target_keyword text,
    auto_advance boolean DEFAULT true NOT NULL,
    CONSTRAINT cf_tasks_cms_type_check CHECK ((cms_type = ANY (ARRAY['shopware_product'::text, 'shopware_category'::text, 'shopware_glossary'::text, 'shopware_blog'::text, 'sulu_page'::text, 'sulu_blog'::text]))),
    CONSTRAINT cf_tasks_locale_check CHECK ((locale = ANY (ARRAY['de-DE'::text, 'de-AT'::text, 'de-CH'::text, 'en-INT'::text, 'fr-FR'::text]))),
    CONSTRAINT cf_tasks_priority_check CHECK ((priority = ANY (ARRAY['high'::text, 'medium'::text, 'low'::text]))),
    CONSTRAINT cf_tasks_status_check CHECK ((status = ANY (ARRAY['open'::text, 'briefing'::text, 'researching'::text, 'switching_erlebniswelt'::text, 'creating'::text, 'qa'::text, 'review'::text, 'approved'::text, 'published'::text, 'qa_failed'::text, 'publish_failed'::text]))),
    CONSTRAINT cf_tasks_task_type_check CHECK ((task_type = ANY (ARRAY['product'::text, 'category'::text, 'seo_opportunity'::text, 'blog'::text])))
);

COMMENT ON TABLE demo_cf.cf_tasks IS 'Zentrale Aufgaben-Verwaltung. Eine Zeile pro Locale. Steuert Briefing -> Agent-Pipeline -> Publish.';

COMMENT ON COLUMN demo_cf.cf_tasks.tenant IS 'Mandant (Schema-Praefix), z.B. demo oder kunde_b.';

COMMENT ON COLUMN demo_cf.cf_tasks.cms_type IS 'CMS-Typ: shopware_product | shopware_category | shopware_blog | sulu_page | sulu_blog. Agent 5 schreibt aktuell nur shopware_product/shopware_category zurueck.';

COMMENT ON COLUMN demo_cf.cf_tasks.task_type IS 'Aufgabentyp: product | category | seo_opportunity | blog.';

COMMENT ON COLUMN demo_cf.cf_tasks.priority IS 'Prioritaet: high | medium (default) | low.';

COMMENT ON COLUMN demo_cf.cf_tasks.briefing_data IS 'Dreischichtiges Agent-Briefing (JSONB): live_content (Agent 1 Crawl), seo_context (Keyword/Position/CTR), custom_prompt (menschlich).';

COMMENT ON COLUMN demo_cf.cf_tasks.seo_research_data IS 'Agent-2-Output: XOVI/GSC-Recherche, Wettbewerber, Keyword-Cluster.';

COMMENT ON COLUMN demo_cf.cf_tasks.notes IS 'Interne Notiz — Agent sieht das nicht.';

COMMENT ON COLUMN demo_cf.cf_tasks.qa_notes IS 'QA-Notizen von Agent 4 oder manuellem Review.';

COMMENT ON COLUMN demo_cf.cf_tasks.deleted_at IS 'Soft-Delete: NULL = aktiv, gesetzt = Papierkorb.';

COMMENT ON COLUMN demo_cf.cf_tasks.qa_retry_count IS 'Zaehler fuer fehlgeschlagene QA-Laeufe. Ab 3: Status qa_failed, manueller Eingriff noetig.';

COMMENT ON COLUMN demo_cf.cf_tasks.impact_summary IS 'Menschlich lesbare GSC-Vorher/Nachher-Zusammenfassung (30/60/90 Tage), periodisch geschrieben durch pipelines/impact_calculator. NULL bis mindestens das 30-Tage-Fenster nach der Optimierung vollstaendig vorliegt (siehe demo_cf.optimization_impact.after_window_complete).';

COMMENT ON COLUMN demo_cf.cf_tasks.analyze_competitors IS 'Wenn true: Agent 2 gleicht das Primaer-Keyword gegen competitor_keywords ab und crawlt die Top-3-Konkurrenten-URLs (Headings + Volltext, Issue #35).';

COMMENT ON COLUMN demo_cf.cf_tasks.erlebniswelt IS 'Zuletzt von Agent 5 discovery erkannte Erlebniswelt (Shopware cms-page Name, Fallback cms_page_id). Wird an agents/agent3 fuer erlebniswelt-spezifische field_templates durchgereicht.';

COMMENT ON COLUMN demo_cf.cf_tasks.target_erlebniswelt IS 'Vom Nutzer gewaehlte Ziel-Erlebniswelt (Shopware cms_page_id). Gesetzt = Agent 2 routet nach researching auf switching_erlebniswelt statt creating; wird nach erfolgreichem Wechsel von Agent 5 wieder auf NULL gesetzt.';

COMMENT ON COLUMN demo_cf.cf_tasks.target_keyword IS 'Optionales, manuell gesetztes Ziel-Keyword -- hat Vorrang vor dem automatisch abgeleiteten Opportunity-/GSC-Keyword in Agent 2 (UX-Feedback 2026-07-13).';

COMMENT ON COLUMN demo_cf.cf_tasks.auto_advance IS 'Issue #120: true (Default) = bisheriges Verhalten, Agenten feuern sich nach Erfolg automatisch weiter. false = manuelles Gate, jeder Schritt wird ueber den "Schritt starten"-Button in cf-review einzeln angestossen.';

CREATE SEQUENCE demo_cf.cf_tasks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.cf_tasks_id_seq OWNED BY demo_cf.cf_tasks.id;

CREATE TABLE demo_cf.cf_term_context (
    term text NOT NULL,
    context text NOT NULL,
    source_url text,
    source_label text,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    wikidata_id text,
    gnd_id text,
    wikidata_label text,
    wikipedia_url text,
    facts text,
    glossary_urls jsonb DEFAULT '{}'::jsonb NOT NULL,
    synonyms text[] DEFAULT '{}'::text[] NOT NULL,
    wikidata_label_en text,
    wikipedia_url_en text
);

COMMENT ON TABLE demo_cf.cf_term_context IS 'Disambiguierung mehrdeutiger Fachbegriffe + kuratierte Referenzquelle fuer Agent 3. Marktunabhaengig (Gegenstueck zu market_profiles.glossary, das pro Locale gilt).';

COMMENT ON COLUMN demo_cf.cf_term_context.term IS 'Der mehrdeutige Fachbegriff, exakt wie er in Keywords auftaucht (Matching per ILIKE-Substring in Agent 2).';

COMMENT ON COLUMN demo_cf.cf_term_context.context IS 'Disambiguierungs-Hinweis fuer Agent 3: in welchem Sinn der Begriff hier verwendet werden soll.';

COMMENT ON COLUMN demo_cf.cf_term_context.wikidata_id IS 'Wikidata Q-ID (z.B. "Q286") fuer maschinenlesbare Entitaets-Zuordnung (sameAs). Manuell verifiziert, kein Automatismus. Aktuell von keinem Agenten gelesen.';

COMMENT ON COLUMN demo_cf.cf_term_context.gnd_id IS 'GND-ID (Deutsche Nationalbibliothek, z.B. "4034974-3") - i.d.R. als Wikidata-Property P227 der wikidata_id-Entitaet mitgeliefert, keine separate Recherche noetig.';

COMMENT ON COLUMN demo_cf.cf_term_context.wikidata_label IS 'Deutsches (Fallback: englisches) Wikidata-Label der wikidata_id-Entitaet, zum Zeitpunkt der manuellen Verifizierung mitgespeichert - macht die Q-ID im Agent-3-Prompt tatsaechlich lesbar, ohne bei jedem Pipeline-Lauf live gegen Wikidata nachzufragen.';

COMMENT ON COLUMN demo_cf.cf_term_context.wikipedia_url IS 'Deutscher Wikipedia-Artikel der wikidata_id-Entitaet (Sitelink), beim Verifizieren mitgespeichert. Nur Referenz/Anzeige, kein Agent liest diese Spalte.';

COMMENT ON COLUMN demo_cf.cf_term_context.facts IS 'Sachliche Referenz zum Begriff (z.B. Wikipedia-Zusammenfassung), getrennt von context (Disambiguierungs-ANWEISUNG). Vom Kurator editierbar, optional vorbefuellt beim Verifizieren einer Wikidata-Zuordnung (nur wenn facts noch leer ist - COALESCE, kein Ueberschreiben bereits kuratierter Fakten). Von Agent 3 als vierte FAKTENTREUE-Quelle nutzbar.';

COMMENT ON COLUMN demo_cf.cf_term_context.glossary_urls IS 'Glossar-Seiten-URL pro Locale, z.B. {"de-DE": "https://example.de/k/glossar/begriff", "de-AT": "https://example.at/k/glossar/begriff"}. Ersetzt das einspaltige glossary_url aus Migration 50 (konnte Mehrdomain-Realitaet nicht abbilden). Manuell gepflegt.';

COMMENT ON COLUMN demo_cf.cf_term_context.synonyms IS 'Weitere Woerter/Schreibweisen, die dieselbe kuratierte Zeile triggern sollen (z.B. regionale Varianten wie "Wohnmotorwagen" fuer "Wohnmobil"). Agent 2 matcht Task-Keywords gegen term ODER jeden Eintrag hier.';

COMMENT ON COLUMN demo_cf.cf_term_context.wikidata_label_en IS 'Englische Bezeichnung der wikidata_id-Entitaet, beim Verifizieren mitgespeichert. Agent 3 nutzt sie fuer en-INT, sonst gilt wikidata_label.';

COMMENT ON COLUMN demo_cf.cf_term_context.wikipedia_url_en IS 'Englischer Wikipedia-Artikel der wikidata_id-Entitaet (Sitelink), beim Verifizieren mitgespeichert. Agent 3 nutzt ihn fuer en-INT als sameAs, sonst gilt wikipedia_url.';

CREATE TABLE demo_cf.content_backups (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    draft_id bigint,
    url text NOT NULL,
    locale text NOT NULL,
    cms_type text NOT NULL,
    cms_id text,
    backup_data jsonb NOT NULL,
    backup_reason text DEFAULT 'pre_write'::text NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    restored_at timestamp with time zone
);

COMMENT ON TABLE demo_cf.content_backups IS 'Backup vor jedem Schreibvorgang (Agent 5). backup_data = kompletter Snapshot vor dem Ueberschreiben.';

COMMENT ON COLUMN demo_cf.content_backups.restored_at IS 'Gesetzt wenn dieses Backup wiederhergestellt wurde (Rollback durch cf-review).';

CREATE SEQUENCE demo_cf.content_backups_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.content_backups_id_seq OWNED BY demo_cf.content_backups.id;

CREATE TABLE demo_cf.content_drafts (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    url text,
    product_id text,
    sales_channel text,
    locale text DEFAULT 'de-DE'::text NOT NULL,
    content_type text DEFAULT 'product_page'::text NOT NULL,
    mode text DEFAULT 'optimize'::text NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    meta_title text,
    meta_description text,
    h1 text,
    body text,
    body_format text DEFAULT 'html'::text NOT NULL,
    target_keywords text[],
    extra jsonb,
    topic text,
    platform text,
    image_refs text[],
    source_type text,
    source_ref text,
    parent_draft_id bigint,
    briefing_snapshot jsonb,
    model text,
    prompt_version text,
    dify_run_id text,
    tokens_prompt integer,
    tokens_completion integer,
    qa_passed boolean,
    qa_notes text,
    approved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone,
    written_at timestamp with time zone,
    deleted_at timestamp with time zone,
    rejection_reason text,
    rejected_at timestamp with time zone,
    CONSTRAINT content_drafts_body_format_check CHECK ((body_format = ANY (ARRAY['markdown'::text, 'html'::text, 'twig'::text, 'text'::text]))),
    CONSTRAINT content_drafts_content_type_check CHECK ((content_type = ANY (ARRAY['product_page'::text, 'category'::text, 'blog'::text, 'social'::text, 'newsletter'::text]))),
    CONSTRAINT content_drafts_locale_check CHECK ((locale = ANY (ARRAY['de-DE'::text, 'de-AT'::text, 'de-CH'::text, 'en-INT'::text, 'fr-FR'::text]))),
    CONSTRAINT content_drafts_mode_check CHECK ((mode = ANY (ARRAY['new'::text, 'optimize'::text, 'market_derive'::text, 'social'::text]))),
    CONSTRAINT content_drafts_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'in_qa'::text, 'approved'::text, 'rejected'::text, 'written'::text, 'qa_failed'::text, 'publish_failed'::text])))
);

COMMENT ON TABLE demo_cf.content_drafts IS 'Content-Entwuerfe (Agent 3). Eine Zeile pro Locale/Content-Type. Gesteuert durch cf_tasks.';

COMMENT ON COLUMN demo_cf.content_drafts.mode IS 'Erstellungsmodus: new | optimize | market_derive | social (Social-Media-Varianten aus Agent 3).';

COMMENT ON COLUMN demo_cf.content_drafts.body_format IS 'Format des body-Feldes: markdown | html | twig (CMS-Content) | text (Social-Media-Varianten, kein Markup).';

COMMENT ON COLUMN demo_cf.content_drafts.extra IS 'Typ-spezifische Felder je content_type (z.B. short_text, highlights, faq, internal_links).';

COMMENT ON COLUMN demo_cf.content_drafts.parent_draft_id IS 'Social-/Newsletter-Derivate haengen am freigegebenen Blog-Entwurf.';

COMMENT ON COLUMN demo_cf.content_drafts.rejection_reason IS 'Kommentar des Reviewers bei Ablehnung (cf-review). NULL wenn nie abgelehnt oder nach erneuter Freigabe zurueckgesetzt.';

COMMENT ON COLUMN demo_cf.content_drafts.rejected_at IS 'Zeitstempel der letzten Ablehnung, analog zu approved_at. Wird per Trigger gesetzt.';

CREATE SEQUENCE demo_cf.content_drafts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.content_drafts_id_seq OWNED BY demo_cf.content_drafts.id;

CREATE TABLE demo_cf.content_optimizations (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    draft_id bigint,
    url text NOT NULL,
    locale text NOT NULL,
    cms_type text NOT NULL,
    optimized_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    fields_changed text[],
    version integer DEFAULT 1 NOT NULL,
    tenant text DEFAULT 'demo'::text NOT NULL,
    position_before numeric(8,2),
    ctr_before numeric(6,4),
    impressions_before integer
);

COMMENT ON TABLE demo_cf.content_optimizations IS 'Tracking jeder Optimierung: wann, welche Felder, welche Version.';

COMMENT ON COLUMN demo_cf.content_optimizations.position_before IS 'GSC-Durchschnittsposition 28 Tage vor Optimierung (Vorher/Nachher-Vergleich in der App, Issue #23).';

COMMENT ON COLUMN demo_cf.content_optimizations.ctr_before IS 'GSC-CTR 28 Tage vor Optimierung.';

COMMENT ON COLUMN demo_cf.content_optimizations.impressions_before IS 'GSC-Impressionen 28 Tage vor Optimierung.';

CREATE SEQUENCE demo_cf.content_optimizations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.content_optimizations_id_seq OWNED BY demo_cf.content_optimizations.id;

CREATE TABLE demo_cf.field_blocklist (
    id bigint NOT NULL,
    pattern text NOT NULL,
    match_on text DEFAULT 'field_key'::text NOT NULL,
    reason text,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT field_blocklist_match_on_check CHECK ((match_on = ANY (ARRAY['field_key'::text, 'type'::text])))
);

COMMENT ON TABLE demo_cf.field_blocklist IS 'Globale Sperrliste: Felder, die NIE vom Agenten angefasst werden.';

CREATE SEQUENCE demo_cf.field_blocklist_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.field_blocklist_id_seq OWNED BY demo_cf.field_blocklist.id;

CREATE TABLE demo_cf.field_templates (
    id bigint NOT NULL,
    content_type text NOT NULL,
    erlebniswelt text DEFAULT ''::text NOT NULL,
    field_key text NOT NULL,
    label text,
    instruction text NOT NULL,
    format text DEFAULT 'plaintext'::text NOT NULL,
    constraints jsonb,
    store_as text DEFAULT 'extra'::text NOT NULL,
    shopware_target text,
    target_kind text,
    protected boolean DEFAULT false NOT NULL,
    auto_discovered boolean DEFAULT false NOT NULL,
    target_map jsonb,
    sort_order integer DEFAULT 100 NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT field_templates_format_check CHECK ((format = ANY (ARRAY['html'::text, 'plaintext'::text, 'pipe_list'::text, 'heading_text'::text, 'faq'::text, 'keywords'::text, 'links'::text]))),
    CONSTRAINT field_templates_store_as_check CHECK ((store_as = ANY (ARRAY['meta_title'::text, 'meta_description'::text, 'h1'::text, 'body'::text, 'keywords'::text, 'extra'::text, 'defined_terms_json'::text]))),
    CONSTRAINT field_templates_target_kind_check CHECK ((target_kind = ANY (ARRAY['customfield'::text, 'native'::text, 'editor_slot'::text, 'twig_readonly'::text])))
);

COMMENT ON TABLE demo_cf.field_templates IS 'Registry: welche Felder Agent 3 erzeugt und Agent 5 zurueckschreibt.';

CREATE SEQUENCE demo_cf.field_templates_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE demo_cf.field_templates_id_seq OWNED BY demo_cf.field_templates.id;

CREATE TABLE demo_cf.market_profiles (
    locale text NOT NULL,
    sales_channel text,
    extra_prompt text DEFAULT ''::text NOT NULL,
    glossary jsonb DEFAULT '{}'::jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE VIEW demo_cf.optimization_impact AS
 WITH windows(window_days) AS (
         VALUES (30), (60), (90)
        ), locale_channel(locale, sales_channel) AS (
         VALUES ('de-DE'::text,'de'::text), ('de-AT'::text,'at'::text), ('de-CH'::text,'ch'::text), ('en-INT'::text,'international'::text), ('fr-FR'::text,'fr'::text)
        )
 SELECT co.id AS optimization_id,
    co.tenant,
    co.task_id,
    co.url,
    co.locale,
    lc.sales_channel,
    co.cms_type,
    co.optimized_at,
    w.window_days,
    ((co.optimized_at)::date - w.window_days) AS before_window_start,
    ((co.optimized_at)::date - 1) AS before_window_end,
    ((co.optimized_at)::date + 1) AS after_window_start,
    ((co.optimized_at)::date + w.window_days) AS after_window_end,
    ((((co.optimized_at)::date + w.window_days) + 3) <= CURRENT_DATE) AS after_window_complete,
    b.avg_position AS position_before,
    a.avg_position AS position_after,
    round((b.avg_position - a.avg_position), 2) AS position_improvement,
    b.ctr AS ctr_before,
    a.ctr AS ctr_after,
    round((a.ctr - b.ctr), 4) AS ctr_delta_pct_points,
    b.impressions AS impressions_before,
    a.impressions AS impressions_after,
    round(((100.0 * ((a.impressions - b.impressions))::numeric) / (NULLIF(b.impressions, 0))::numeric), 1) AS impressions_delta_pct,
    b.clicks AS clicks_before,
    a.clicks AS clicks_after,
    round(((100.0 * ((a.clicks - b.clicks))::numeric) / (NULLIF(b.clicks, 0))::numeric), 1) AS clicks_delta_pct,
    mb.conversions AS conversions_before,
    ma.conversions AS conversions_after,
    round(((100.0 * ((ma.conversions - mb.conversions))::numeric) / (NULLIF(mb.conversions, 0))::numeric), 1) AS conversions_delta_pct,
    mb.revenue AS revenue_before,
    ma.revenue AS revenue_after,
    round(((100.0 * (ma.revenue - mb.revenue)) / NULLIF(mb.revenue, (0)::numeric)), 1) AS revenue_delta_pct
   FROM ((((((demo_cf.content_optimizations co
     CROSS JOIN windows w)
     LEFT JOIN locale_channel lc ON ((lc.locale = co.locale)))
     LEFT JOIN LATERAL ( SELECT round((sum(((m.impressions)::numeric * m.avg_position)) / (NULLIF(sum(m.impressions), 0))::numeric), 2) AS avg_position,
            sum(m.impressions) AS impressions,
            sum(m.clicks) AS clicks,
                CASE
                    WHEN (sum(m.impressions) > 0) THEN round(((sum(m.clicks))::numeric / (sum(m.impressions))::numeric), 4)
                    ELSE NULL::numeric
                END AS ctr
           FROM demo.gsc_page_metrics m
          WHERE ((m.url = co.url) AND (m.sales_channel = lc.sales_channel) AND ((m.date >= ((co.optimized_at)::date - w.window_days)) AND (m.date <= ((co.optimized_at)::date - 1))))) b ON (true))
     LEFT JOIN LATERAL ( SELECT round((sum(((m.impressions)::numeric * m.avg_position)) / (NULLIF(sum(m.impressions), 0))::numeric), 2) AS avg_position,
            sum(m.impressions) AS impressions,
            sum(m.clicks) AS clicks,
                CASE
                    WHEN (sum(m.impressions) > 0) THEN round(((sum(m.clicks))::numeric / (sum(m.impressions))::numeric), 4)
                    ELSE NULL::numeric
                END AS ctr
           FROM demo.gsc_page_metrics m
          WHERE ((m.url = co.url) AND (m.sales_channel = lc.sales_channel) AND ((m.date >= ((co.optimized_at)::date + 1)) AND (m.date <= ((co.optimized_at)::date + w.window_days))))) a ON (true))
     LEFT JOIN LATERAL ( SELECT sum(mc.conversions) AS conversions,
            sum(mc.revenue) AS revenue
           FROM demo.matomo_page_conversions mc
          WHERE ((mc.url = co.url) AND (mc.sales_channel = lc.sales_channel) AND ((mc.date >= ((co.optimized_at)::date - w.window_days)) AND (mc.date <= ((co.optimized_at)::date - 1))))) mb ON (true))
     LEFT JOIN LATERAL ( SELECT sum(mc.conversions) AS conversions,
            sum(mc.revenue) AS revenue
           FROM demo.matomo_page_conversions mc
          WHERE ((mc.url = co.url) AND (mc.sales_channel = lc.sales_channel) AND ((mc.date >= ((co.optimized_at)::date + 1)) AND (mc.date <= ((co.optimized_at)::date + w.window_days))))) ma ON (true));

COMMENT ON VIEW demo_cf.optimization_impact IS 'GSC- + Matomo-Vorher/Nachher-Vergleich je Optimierung x Fenstergroesse (30/60/90 Tage). Long-Format: eine Zeile je (optimization_id, window_days) - in der App mit WHERE window_days = ${window} filtern. Quellen: demo.gsc_page_metrics (Position/CTR/Impressionen/Klicks), demo.matomo_page_conversions (Conversions/Umsatz, nur fuer optimierte URLs befuellt).';

COMMENT ON COLUMN demo_cf.optimization_impact.after_window_complete IS 'true erst wenn optimized_at + window_days + 3 Tage GSC-Meldeverzug in der Vergangenheit liegen. Vor diesem Zeitpunkt sind die after_*-Werte unvollstaendig und sollten nicht interpretiert werden.';

COMMENT ON COLUMN demo_cf.optimization_impact.position_improvement IS 'before - after (NICHT after - before). Positiv = Verbesserung, da eine niedrigere Position besser ist.';

COMMENT ON COLUMN demo_cf.optimization_impact.ctr_delta_pct_points IS 'after - before, in Prozentpunkten. Positiv = Verbesserung.';

COMMENT ON COLUMN demo_cf.optimization_impact.impressions_delta_pct IS 'Relative Veraenderung in %: 100*(after-before)/before. Positiv = Verbesserung. NULL wenn before=0.';

COMMENT ON COLUMN demo_cf.optimization_impact.conversions_before IS 'Summe Matomo-Goal-/Ecommerce-Konversionen ueber alle Goals im Vorher-Fenster. NULL wenn matomo_page_conversions fuer diese URL/diesen Zeitraum noch keine Daten hat (z.B. Goal erst nach der Optimierung angelegt), nicht 0.';

COMMENT ON COLUMN demo_cf.optimization_impact.revenue_delta_pct IS 'Relative Umsatzveraenderung in %: 100*(after-before)/before. Positiv = Verbesserung. NULL wenn before=0 oder before NULL (keine Konversionen im Vorher-Fenster).';

CREATE TABLE demo_cf.prompt_texts (
    prompt_key text NOT NULL,
    category text DEFAULT ''::text,
    description text DEFAULT ''::text,
    body text NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE shared.alert_state (
    alert_key text NOT NULL,
    last_sent_at timestamp with time zone DEFAULT now() NOT NULL
);

COMMENT ON TABLE shared.alert_state IS 'Wann welche Alarm-Mail zuletzt verschickt wurde (Wiederholsperre, Issue #532).';

CREATE TABLE shared.cf_cron_status (
    job_name text NOT NULL,
    label text NOT NULL,
    schedule text NOT NULL,
    status text DEFAULT 'unknown'::text NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    last_error text,
    last_duration_seconds double precision,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT cf_cron_status_status_check CHECK ((status = ANY (ARRAY['running'::text, 'success'::text, 'error'::text, 'unknown'::text])))
);

COMMENT ON TABLE shared.cf_cron_status IS 'Cronjob-Statusverfolgung fuer die Administration-Statusseite in cf-review. Jede Pipeline schreibt running/success/error selbst (siehe pipelines/*/cron_status.py bzw. core/cron/trash-cleanup-*.sql).';

CREATE TABLE shared.dataforseo_api_costs (
    id bigint NOT NULL,
    tenant_slug text NOT NULL,
    call_type text NOT NULL,
    cost_usd numeric(10,4) NOT NULL,
    eur_rate numeric(10,6) NOT NULL,
    cost_eur numeric(10,4) NOT NULL,
    called_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    eur_rate_estimated boolean DEFAULT false NOT NULL
);

COMMENT ON TABLE shared.dataforseo_api_costs IS 'Ein Eintrag pro DataForSEO-API-Call mit tatsaechlichen Kosten. cost_usd kommt 1:1 aus der DataForSEO-Response (dataforseo_client.py::cost_of()), eur_rate ist der an called_at::date gueltige EZB-Tageskurs (shared.ecb_exchange_rates), cost_eur ist zum Zeitpunkt des Calls berechnet und fest gespeichert -- NICHT nachtraeglich mit dem aktuellen Kurs neu berechnet, damit historische Kosten stabil bleiben. call_type ist ein freies Label je Aufrufer (z.B. keyword_ranking, domain_keywords, competitor_analysis, competitor_discovery, own_visibility_index, etv_backfill, ai_visibility) -- bewusst kein CHECK-Constraint, da neue Call-Typen (z.B. weitere Labs-Endpunkte) haeufiger dazukommen als bei field_templates.format/store_as.';

COMMENT ON COLUMN shared.dataforseo_api_costs.eur_rate_estimated IS 'true nur im Ausnahmefall, in dem weder ein gecachter noch ein frisch abrufbarer EZB-Kurs verfuegbar war -- eur_rate ist dann ein 1:1-USD/EUR-Platzhalter, kein echter Kurs. UI (dataforseo_costs.html) zeigt dann ein "geschätzt"-Badge, analog Issue #164.';

CREATE SEQUENCE shared.dataforseo_api_costs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE shared.dataforseo_api_costs_id_seq OWNED BY shared.dataforseo_api_costs.id;

CREATE TABLE shared.dataforseo_raw_responses (
    id bigint NOT NULL,
    tenant_slug text NOT NULL,
    endpoint text NOT NULL,
    request jsonb NOT NULL,
    response jsonb NOT NULL,
    cost_usd numeric(10,4) NOT NULL,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE shared.dataforseo_raw_responses IS 'Vollstaendige bezahlte DataForSEO-Antworten. Nur Live-API, keine Sandbox-Daten. Die Zugangsdaten stehen nicht darin, sie gehen als HTTP-Basic-Auth an DataForSEO.';

CREATE SEQUENCE shared.dataforseo_raw_responses_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE shared.dataforseo_raw_responses_id_seq OWNED BY shared.dataforseo_raw_responses.id;

CREATE TABLE shared.ecb_exchange_rates (
    rate_date date NOT NULL,
    usd_eur_rate numeric(10,6) NOT NULL,
    fetched_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE shared.ecb_exchange_rates IS 'Tages-Cache des EZB-Referenzkurses USD->EUR. Ein Eintrag pro Kalendertag, lazy befuellt beim ersten DataForSEO-Call des Tages -- vermeidet einen externen HTTP-Call pro einzelnem DataForSEO-Call. An Wochenenden/Feiertagen liefert die EZB den letzten gueltigen Kurs, der dann unter dem jeweils angefragten Datum gespeichert wird.';

CREATE TABLE shared.platform_settings (
    key text NOT NULL,
    value text DEFAULT ''::text NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

COMMENT ON TABLE shared.platform_settings IS 'Einstellungen der ganzen Plattform, nicht eines Mandanten. Pflege per SQL durch den Betreiber.';

COMMENT ON COLUMN shared.platform_settings.key IS 'error_mail_to: Empfaenger der n8n-Fehler-Mail, leer = keine Mail.';

CREATE TABLE shared.schema_migrations (
    filename text NOT NULL,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);

COMMENT ON TABLE shared.schema_migrations IS 'Angewendete Migrationsdateien aus core/init/. Pflege per deploy/migrate.sh, Bestand per --baseline.';

CREATE TABLE shared.tenant_credentials (
    tenant_slug text NOT NULL,
    service text NOT NULL,
    encrypted_value bytea NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    field_updated_at jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT tenant_credentials_service_check CHECK ((service = ANY (ARRAY['gsc'::text, 'dataforseo'::text, 'matomo'::text, 'shopware_read'::text, 'shopware_write'::text, 'sitecrawl'::text, 'google_ads'::text, 'sulu'::text, 'bing_webmaster'::text])))
);

COMMENT ON TABLE shared.tenant_credentials IS 'Verschluesselte API-Zugangsdaten pro Mandant/Schnittstelle, ersetzt die bisherigen statischen .dlt/secrets.toml-Dateien. encrypted_value ist ein mit Fernet (app/tenant_crypto.py, Schluessel TENANT_CREDENTIALS_ENCRYPTION_KEY) verschluesseltes JSON-Objekt mit den service-spezifischen Feldern (z.B. client_id/client_secret). service-Liste bewusst per CHECK begrenzt (siehe docs/, Abschnitt field_templates.format/store_as) -- neue Schnittstelle = neue Migration, kein Freitext.';

COMMENT ON COLUMN shared.tenant_credentials.field_updated_at IS 'Pro-Feld-Zeitstempel, z.B. {"client_id": "2026-09-12T10:00:00Z"}. Klartext-JSON -- enthaelt nur ISO-Zeitstempel, keine Secrets. Unabhaengig von encrypted_value, das weiterhin das komplette Credential-Set verschluesselt haelt.';

CREATE TABLE shared.tenants (
    slug text NOT NULL,
    display_name text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

COMMENT ON TABLE shared.tenants IS 'Mandanten-Registry. slug = Schema-Prefix fuer <slug> (DWH) und <slug>_cf (Management-Layer), muss dem Muster aus app/config.py::_SCHEMA_RE entsprechen (^[a-z_][a-z0-9_]*$).';

ALTER TABLE ONLY demo.audit_findings ALTER COLUMN id SET DEFAULT nextval('demo.audit_findings_id_seq'::regclass);

ALTER TABLE ONLY demo.crawl_pages ALTER COLUMN id SET DEFAULT nextval('demo.crawl_pages_id_seq'::regclass);

ALTER TABLE ONLY demo.dataforseo_ai_citation_items ALTER COLUMN id SET DEFAULT nextval('demo.dataforseo_ai_citation_items_id_seq'::regclass);

ALTER TABLE ONLY demo.dataforseo_ai_citations ALTER COLUMN id SET DEFAULT nextval('demo.dataforseo_ai_citations_id_seq'::regclass);

ALTER TABLE ONLY demo.dataforseo_keywords ALTER COLUMN id SET DEFAULT nextval('demo.dataforseo_keywords_id_seq'::regclass);

ALTER TABLE ONLY demo.gsc_page_metrics ALTER COLUMN id SET DEFAULT nextval('demo.gsc_page_metrics_id_seq'::regclass);

ALTER TABLE ONLY demo.gsc_page_queries ALTER COLUMN id SET DEFAULT nextval('demo.gsc_page_queries_id_seq'::regclass);

ALTER TABLE ONLY demo.matomo_page_metrics ALTER COLUMN id SET DEFAULT nextval('demo.matomo_page_metrics_id_seq'::regclass);

ALTER TABLE ONLY demo.shopware_categories ALTER COLUMN id SET DEFAULT nextval('demo.shopware_categories_id_seq'::regclass);

ALTER TABLE ONLY demo.shopware_pages ALTER COLUMN id SET DEFAULT nextval('demo.shopware_pages_id_seq'::regclass);

ALTER TABLE ONLY demo.shopware_products ALTER COLUMN id SET DEFAULT nextval('demo.shopware_products_id_seq'::regclass);

ALTER TABLE ONLY demo.site_broken_external_link_history ALTER COLUMN id SET DEFAULT nextval('demo.site_broken_external_link_history_id_seq'::regclass);

ALTER TABLE ONLY demo.site_broken_external_links ALTER COLUMN id SET DEFAULT nextval('demo.site_broken_external_links_id_seq'::regclass);

ALTER TABLE ONLY demo.site_filter_url_history ALTER COLUMN id SET DEFAULT nextval('demo.site_filter_url_history_id_seq'::regclass);

ALTER TABLE ONLY demo.site_internal_links ALTER COLUMN id SET DEFAULT nextval('demo.site_internal_links_id_seq'::regclass);

ALTER TABLE ONLY demo.site_orphan_history ALTER COLUMN id SET DEFAULT nextval('demo.site_orphan_history_id_seq'::regclass);

ALTER TABLE ONLY demo.site_pages ALTER COLUMN id SET DEFAULT nextval('demo.site_pages_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.agent_errors ALTER COLUMN id SET DEFAULT nextval('demo_cf.agent_errors_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.cf_agent_runs ALTER COLUMN id SET DEFAULT nextval('demo_cf.cf_agent_runs_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.cf_category_data ALTER COLUMN id SET DEFAULT nextval('demo_cf.cf_category_data_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.cf_competitor_urls ALTER COLUMN id SET DEFAULT nextval('demo_cf.cf_competitor_urls_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.cf_product_data ALTER COLUMN id SET DEFAULT nextval('demo_cf.cf_product_data_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.cf_seo_opportunities ALTER COLUMN id SET DEFAULT nextval('demo_cf.cf_seo_opportunities_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.cf_task_status_history ALTER COLUMN id SET DEFAULT nextval('demo_cf.cf_task_status_history_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.cf_tasks ALTER COLUMN id SET DEFAULT nextval('demo_cf.cf_tasks_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.content_backups ALTER COLUMN id SET DEFAULT nextval('demo_cf.content_backups_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.content_drafts ALTER COLUMN id SET DEFAULT nextval('demo_cf.content_drafts_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.content_optimizations ALTER COLUMN id SET DEFAULT nextval('demo_cf.content_optimizations_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.field_blocklist ALTER COLUMN id SET DEFAULT nextval('demo_cf.field_blocklist_id_seq'::regclass);

ALTER TABLE ONLY demo_cf.field_templates ALTER COLUMN id SET DEFAULT nextval('demo_cf.field_templates_id_seq'::regclass);

ALTER TABLE ONLY shared.dataforseo_api_costs ALTER COLUMN id SET DEFAULT nextval('shared.dataforseo_api_costs_id_seq'::regclass);

ALTER TABLE ONLY shared.dataforseo_raw_responses ALTER COLUMN id SET DEFAULT nextval('shared.dataforseo_raw_responses_id_seq'::regclass);

ALTER TABLE ONLY demo.ai_visibility_index
    ADD CONSTRAINT ai_visibility_index_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.audit_findings
    ADD CONSTRAINT audit_findings_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.bing_crawl_stats
    ADD CONSTRAINT bing_crawl_stats_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.bing_daily
    ADD CONSTRAINT bing_daily_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.bing_pages
    ADD CONSTRAINT bing_pages_pkey PRIMARY KEY (sales_channel, date, url);

ALTER TABLE ONLY demo.bing_queries
    ADD CONSTRAINT bing_queries_pkey PRIMARY KEY (sales_channel, date, query);

ALTER TABLE ONLY demo.dataforseo_competitor_keywords
    ADD CONSTRAINT competitor_keywords_pkey PRIMARY KEY (competitor_id, keyword);

ALTER TABLE ONLY demo.dataforseo_competitor_sources
    ADD CONSTRAINT competitor_sources_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.dataforseo_competitor_sources
    ADD CONSTRAINT competitor_sources_sales_channel_base_url_key UNIQUE (sales_channel, base_url);

ALTER TABLE ONLY demo.crawl_pages
    ADD CONSTRAINT crawl_pages_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.crawl_pages
    ADD CONSTRAINT crawl_pages_sales_channel_url_key UNIQUE (sales_channel, url);

ALTER TABLE ONLY demo.dataforseo_ai_citation_items
    ADD CONSTRAINT dataforseo_ai_citation_items_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.dataforseo_ai_citation_items
    ADD CONSTRAINT dataforseo_ai_citation_items_sales_channel_keyword_date_ite_key UNIQUE (sales_channel, keyword, date, item_index);

ALTER TABLE ONLY demo.dataforseo_ai_citations
    ADD CONSTRAINT dataforseo_ai_citations_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.dataforseo_ai_citations
    ADD CONSTRAINT dataforseo_ai_citations_sales_channel_keyword_date_key UNIQUE (sales_channel, keyword, date);

ALTER TABLE ONLY demo.dataforseo_backlinks_index
    ADD CONSTRAINT dataforseo_backlinks_index_pkey PRIMARY KEY (domain, date);

ALTER TABLE ONLY demo.dataforseo_backlinks_lost_index
    ADD CONSTRAINT dataforseo_backlinks_lost_index_pkey PRIMARY KEY (domain, date);

ALTER TABLE ONLY demo.dataforseo_backlinks_lost
    ADD CONSTRAINT dataforseo_backlinks_lost_pkey PRIMARY KEY (domain, domain_from);

ALTER TABLE ONLY demo.dataforseo_backlinks_summary
    ADD CONSTRAINT dataforseo_backlinks_summary_pkey PRIMARY KEY (domain);

ALTER TABLE ONLY demo.dataforseo_competitor_keywords_potential
    ADD CONSTRAINT dataforseo_competitor_keywords_potential_pkey PRIMARY KEY (competitor_id, keyword);

ALTER TABLE ONLY demo.dataforseo_competitor_visibility_index
    ADD CONSTRAINT dataforseo_competitor_visibility_index_pkey PRIMARY KEY (competitor_id, date);

ALTER TABLE ONLY demo.dataforseo_keyword_gap_index
    ADD CONSTRAINT dataforseo_keyword_gap_index_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.dataforseo_keyword_gaps
    ADD CONSTRAINT dataforseo_keyword_gaps_pkey PRIMARY KEY (sales_channel, keyword, competitor_id);

ALTER TABLE ONLY demo.dataforseo_keyword_ideas
    ADD CONSTRAINT dataforseo_keyword_ideas_pkey PRIMARY KEY (sales_channel, keyword);

ALTER TABLE ONLY demo.dataforseo_keywords
    ADD CONSTRAINT dataforseo_keywords_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.dataforseo_keywords_potential
    ADD CONSTRAINT dataforseo_keywords_potential_pkey PRIMARY KEY (sales_channel, keyword);

ALTER TABLE ONLY demo.google_ads_campaign_geo
    ADD CONSTRAINT google_ads_campaign_geo_pkey PRIMARY KEY (campaign_id);

ALTER TABLE ONLY demo.google_ads_campaigns
    ADD CONSTRAINT google_ads_campaigns_pkey PRIMARY KEY (sales_channel, campaign_id, date);

ALTER TABLE ONLY demo.google_ads_keywords
    ADD CONSTRAINT google_ads_keywords_pkey PRIMARY KEY (sales_channel, campaign_id, ad_group_id, criterion_id, date);

ALTER TABLE ONLY demo.gsc_ai_page_metrics
    ADD CONSTRAINT gsc_ai_page_metrics_pkey PRIMARY KEY (sales_channel, date, url, country, device);

ALTER TABLE ONLY demo.gsc_page_metrics
    ADD CONSTRAINT gsc_page_metrics_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.gsc_page_queries
    ADD CONSTRAINT gsc_page_queries_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.matomo_ai_agents_overview
    ADD CONSTRAINT matomo_ai_agents_overview_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.matomo_ai_chatbot_requests
    ADD CONSTRAINT matomo_ai_chatbot_requests_pkey PRIMARY KEY (sales_channel, date, chatbot_name, page_url);

ALTER TABLE ONLY demo.matomo_ai_page_discrepancy
    ADD CONSTRAINT matomo_ai_page_discrepancy_pkey PRIMARY KEY (sales_channel, page_url, favoured_by);

ALTER TABLE ONLY demo.matomo_ai_referrals
    ADD CONSTRAINT matomo_ai_referrals_pkey PRIMARY KEY (sales_channel, date, assistant_name);

ALTER TABLE ONLY demo.matomo_bot_tracking_overview
    ADD CONSTRAINT matomo_bot_tracking_overview_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.matomo_goals
    ADD CONSTRAINT matomo_goals_pkey PRIMARY KEY (sales_channel, date, goal_id);

ALTER TABLE ONLY demo.matomo_landingpages
    ADD CONSTRAINT matomo_landingpages_pkey PRIMARY KEY (sales_channel, date, page);

ALTER TABLE ONLY demo.matomo_page_conversions
    ADD CONSTRAINT matomo_page_conversions_pkey PRIMARY KEY (sales_channel, url, date, goal_id);

ALTER TABLE ONLY demo.matomo_page_metrics
    ADD CONSTRAINT matomo_page_metrics_channel_url_date_key UNIQUE (sales_channel, url, date);

ALTER TABLE ONLY demo.matomo_page_metrics
    ADD CONSTRAINT matomo_page_metrics_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.matomo_page_performance
    ADD CONSTRAINT matomo_page_performance_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.matomo_referrers
    ADD CONSTRAINT matomo_referrers_pkey PRIMARY KEY (sales_channel, date, referrer_type);

ALTER TABLE ONLY demo.matomo_visits
    ADD CONSTRAINT matomo_visits_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.own_visibility_index
    ADD CONSTRAINT own_visibility_index_pkey PRIMARY KEY (sales_channel, date);

ALTER TABLE ONLY demo.shopware_categories
    ADD CONSTRAINT shopware_categories_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.shopware_categories
    ADD CONSTRAINT shopware_categories_sales_channel_url_key UNIQUE (sales_channel, url);

ALTER TABLE ONLY demo.shopware_pages
    ADD CONSTRAINT shopware_pages_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.shopware_pages
    ADD CONSTRAINT shopware_pages_sales_channel_url_key UNIQUE (sales_channel, url);

ALTER TABLE ONLY demo.shopware_products
    ADD CONSTRAINT shopware_products_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.shopware_products
    ADD CONSTRAINT shopware_products_sales_channel_product_id_key UNIQUE (sales_channel, product_id);

ALTER TABLE ONLY demo.site_broken_external_link_history
    ADD CONSTRAINT site_broken_external_link_history_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.site_broken_external_link_history
    ADD CONSTRAINT site_broken_external_link_history_sales_channel_date_key UNIQUE (sales_channel, date);

ALTER TABLE ONLY demo.site_broken_external_links
    ADD CONSTRAINT site_broken_external_links_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.site_content_positions
    ADD CONSTRAINT site_content_positions_pkey PRIMARY KEY (sales_channel, url, viewport, element, measured_on);

ALTER TABLE ONLY demo.site_crawl_runs
    ADD CONSTRAINT site_crawl_runs_pkey PRIMARY KEY (sales_channel);

ALTER TABLE ONLY demo.site_filter_url_history
    ADD CONSTRAINT site_filter_url_history_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.site_filter_url_history
    ADD CONSTRAINT site_filter_url_history_sales_channel_date_key UNIQUE (sales_channel, date);

ALTER TABLE ONLY demo.site_internal_links
    ADD CONSTRAINT site_internal_links_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.site_orphan_history
    ADD CONSTRAINT site_orphan_history_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.site_orphan_history
    ADD CONSTRAINT site_orphan_history_sales_channel_date_key UNIQUE (sales_channel, date);

ALTER TABLE ONLY demo.site_pages
    ADD CONSTRAINT site_pages_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo.site_pages
    ADD CONSTRAINT site_pages_sales_channel_url_key UNIQUE (sales_channel, url);

ALTER TABLE ONLY demo.dataforseo_own_domains
    ADD CONSTRAINT xovi_own_domains_pkey PRIMARY KEY (sales_channel);

ALTER TABLE ONLY demo_cf.agent_errors
    ADD CONSTRAINT agent_errors_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_agent_runs
    ADD CONSTRAINT cf_agent_runs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_category_data
    ADD CONSTRAINT cf_category_data_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_category_data
    ADD CONSTRAINT cf_category_data_tenant_category_id_sales_channel_key UNIQUE (tenant, category_id, sales_channel);

ALTER TABLE ONLY demo_cf.cf_competitor_urls
    ADD CONSTRAINT cf_competitor_urls_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_competitor_urls
    ADD CONSTRAINT cf_competitor_urls_tenant_cms_type_cms_id_url_channel_key UNIQUE (tenant, cms_type, cms_id, url, sales_channel);

ALTER TABLE ONLY demo_cf.cf_crawl_selectors
    ADD CONSTRAINT cf_crawl_selectors_pkey PRIMARY KEY (content_type);

ALTER TABLE ONLY demo_cf.cf_locale_map
    ADD CONSTRAINT cf_locale_map_pkey PRIMARY KEY (locale);

ALTER TABLE ONLY demo_cf.cf_product_data
    ADD CONSTRAINT cf_product_data_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_product_data
    ADD CONSTRAINT cf_product_data_tenant_product_id_sales_channel_key UNIQUE (tenant, product_id, sales_channel);

ALTER TABLE ONLY demo_cf.cf_seo_opportunities
    ADD CONSTRAINT cf_seo_opportunities_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_seo_opportunities
    ADD CONSTRAINT cf_seo_opportunities_url_keyword_opportunity_type_locale_key UNIQUE (url, keyword, opportunity_type, locale);

ALTER TABLE ONLY demo_cf.cf_task_status_history
    ADD CONSTRAINT cf_task_status_history_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_tasks
    ADD CONSTRAINT cf_tasks_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.cf_term_context
    ADD CONSTRAINT cf_term_context_pkey PRIMARY KEY (term);

ALTER TABLE ONLY demo_cf.content_backups
    ADD CONSTRAINT content_backups_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.content_drafts
    ADD CONSTRAINT content_drafts_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.content_optimizations
    ADD CONSTRAINT content_optimizations_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.field_blocklist
    ADD CONSTRAINT field_blocklist_match_on_pattern_key UNIQUE (match_on, pattern);

ALTER TABLE ONLY demo_cf.field_blocklist
    ADD CONSTRAINT field_blocklist_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.field_templates
    ADD CONSTRAINT field_templates_content_type_erlebniswelt_field_key_key UNIQUE (content_type, erlebniswelt, field_key);

ALTER TABLE ONLY demo_cf.field_templates
    ADD CONSTRAINT field_templates_pkey PRIMARY KEY (id);

ALTER TABLE ONLY demo_cf.market_profiles
    ADD CONSTRAINT market_profiles_pkey PRIMARY KEY (locale);

ALTER TABLE ONLY demo_cf.prompt_texts
    ADD CONSTRAINT prompt_texts_pkey PRIMARY KEY (prompt_key);

ALTER TABLE ONLY shared.alert_state
    ADD CONSTRAINT alert_state_pkey PRIMARY KEY (alert_key);

ALTER TABLE ONLY shared.cf_cron_status
    ADD CONSTRAINT cf_cron_status_pkey PRIMARY KEY (job_name);

ALTER TABLE ONLY shared.dataforseo_api_costs
    ADD CONSTRAINT dataforseo_api_costs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY shared.dataforseo_raw_responses
    ADD CONSTRAINT dataforseo_raw_responses_pkey PRIMARY KEY (id);

ALTER TABLE ONLY shared.ecb_exchange_rates
    ADD CONSTRAINT ecb_exchange_rates_pkey PRIMARY KEY (rate_date);

ALTER TABLE ONLY shared.platform_settings
    ADD CONSTRAINT platform_settings_pkey PRIMARY KEY (key);

ALTER TABLE ONLY shared.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (filename);

ALTER TABLE ONLY shared.tenant_credentials
    ADD CONSTRAINT tenant_credentials_pkey PRIMARY KEY (tenant_slug, service);

ALTER TABLE ONLY shared.tenants
    ADD CONSTRAINT tenants_pkey PRIMARY KEY (slug);

CREATE INDEX idx_audit_findings_url ON demo.audit_findings USING btree (sales_channel, url);

CREATE INDEX idx_competitor_keywords_keyword ON demo.dataforseo_competitor_keywords USING btree (lower(keyword));

CREATE INDEX idx_crawl_pages_url ON demo.crawl_pages USING btree (sales_channel, url);

CREATE INDEX idx_dataforseo_ai_citation_items_lookup ON demo.dataforseo_ai_citation_items USING btree (sales_channel, lower(keyword), date DESC);

CREATE INDEX idx_dataforseo_ai_citations_channel_date ON demo.dataforseo_ai_citations USING btree (sales_channel, date);

CREATE INDEX idx_dataforseo_keywords_channel ON demo.dataforseo_keywords USING btree (sales_channel, date);

CREATE INDEX idx_dataforseo_keywords_kw_date ON demo.dataforseo_keywords USING btree (keyword, date);

CREATE INDEX idx_google_ads_campaigns_channel ON demo.google_ads_campaigns USING btree (sales_channel, date);

CREATE INDEX idx_google_ads_keywords_channel ON demo.google_ads_keywords USING btree (sales_channel, date);

CREATE INDEX idx_google_ads_keywords_kw ON demo.google_ads_keywords USING btree (lower(keyword_text));

CREATE INDEX idx_gsc_page_metrics_url_date ON demo.gsc_page_metrics USING btree (sales_channel, url, date);

CREATE INDEX idx_gsc_page_queries_url_date ON demo.gsc_page_queries USING btree (sales_channel, url, date);

CREATE INDEX idx_matomo_page_url_date ON demo.matomo_page_metrics USING btree (sales_channel, url, date);

CREATE INDEX idx_shopware_categories_channel_url ON demo.shopware_categories USING btree (sales_channel, url);

CREATE INDEX idx_shopware_pages_channel_url ON demo.shopware_pages USING btree (sales_channel, url);

CREATE INDEX idx_site_broken_ext_links_channel_target ON demo.site_broken_external_links USING btree (sales_channel, target_url);

CREATE INDEX idx_site_links_channel_source ON demo.site_internal_links USING btree (sales_channel, source_url);

CREATE INDEX idx_site_links_channel_target ON demo.site_internal_links USING btree (sales_channel, target_url);

CREATE INDEX idx_site_pages_channel_url ON demo.site_pages USING btree (sales_channel, url);

CREATE INDEX site_sd_issues_channel_severity_idx ON demo.site_sd_issues USING btree (sales_channel, severity);

CREATE INDEX idx_agent_errors_agent ON demo_cf.agent_errors USING btree (agent, created_at);

CREATE INDEX idx_agent_errors_task ON demo_cf.agent_errors USING btree (task_id);

CREATE INDEX idx_cf_agent_runs_task_agent ON demo_cf.cf_agent_runs USING btree (task_id, agent, started_at DESC);

CREATE INDEX idx_cf_category_data_category ON demo_cf.cf_category_data USING btree (category_id);

CREATE INDEX idx_cf_category_data_tenant ON demo_cf.cf_category_data USING btree (tenant, sales_channel);

CREATE INDEX idx_cf_competitor_urls_entity ON demo_cf.cf_competitor_urls USING btree (tenant, cms_type, cms_id);

CREATE INDEX idx_cf_product_data_product ON demo_cf.cf_product_data USING btree (product_id);

CREATE INDEX idx_cf_product_data_tenant ON demo_cf.cf_product_data USING btree (tenant, sales_channel);

CREATE INDEX idx_cf_task_status_history_task ON demo_cf.cf_task_status_history USING btree (task_id, changed_at);

CREATE INDEX idx_cf_tasks_cms_locale ON demo_cf.cf_tasks USING btree (cms_type, locale) WHERE (deleted_at IS NULL);

CREATE INDEX idx_cf_tasks_opportunity ON demo_cf.cf_tasks USING btree (opportunity_id);

CREATE INDEX idx_cf_tasks_status ON demo_cf.cf_tasks USING btree (status) WHERE (deleted_at IS NULL);

CREATE INDEX idx_cf_tasks_tenant_status ON demo_cf.cf_tasks USING btree (tenant, status) WHERE (deleted_at IS NULL);

CREATE INDEX idx_cf_tasks_url ON demo_cf.cf_tasks USING btree (url) WHERE (deleted_at IS NULL);

CREATE INDEX idx_content_backups_task ON demo_cf.content_backups USING btree (task_id);

CREATE INDEX idx_content_backups_url ON demo_cf.content_backups USING btree (url, locale);

CREATE INDEX idx_content_drafts_locale ON demo_cf.content_drafts USING btree (locale) WHERE (deleted_at IS NULL);

CREATE INDEX idx_content_drafts_parent ON demo_cf.content_drafts USING btree (parent_draft_id);

CREATE INDEX idx_content_drafts_status ON demo_cf.content_drafts USING btree (status) WHERE (deleted_at IS NULL);

CREATE INDEX idx_content_drafts_task ON demo_cf.content_drafts USING btree (task_id) WHERE (deleted_at IS NULL);

CREATE INDEX idx_content_optimizations_tenant_url ON demo_cf.content_optimizations USING btree (tenant, url, locale, optimized_at);

CREATE INDEX idx_content_optimizations_url ON demo_cf.content_optimizations USING btree (url, locale);

CREATE INDEX idx_field_templates_lookup ON demo_cf.field_templates USING btree (content_type, erlebniswelt, active, sort_order);

CREATE INDEX idx_seo_opp_priority_score ON demo_cf.cf_seo_opportunities USING btree (priority_score DESC NULLS LAST);

CREATE INDEX idx_seo_opp_task ON demo_cf.cf_seo_opportunities USING btree (task_id);

CREATE INDEX idx_seo_opp_tenant_locale_status ON demo_cf.cf_seo_opportunities USING btree (tenant, locale, status, impressions DESC);

CREATE INDEX idx_seo_opp_url ON demo_cf.cf_seo_opportunities USING btree (url);

CREATE INDEX dataforseo_raw_responses_lookup_idx ON shared.dataforseo_raw_responses USING btree (tenant_slug, endpoint, fetched_at DESC);

CREATE INDEX idx_dataforseo_api_costs_tenant_called_at ON shared.dataforseo_api_costs USING btree (tenant_slug, called_at);

CREATE TRIGGER trg_cf_seo_opp_touch BEFORE UPDATE ON demo_cf.cf_seo_opportunities FOR EACH ROW EXECUTE FUNCTION demo_cf.cf_seo_opportunities_touch();

CREATE TRIGGER trg_cf_tasks_status_history AFTER UPDATE ON demo_cf.cf_tasks FOR EACH ROW EXECUTE FUNCTION demo_cf.cf_tasks_log_status_change();

CREATE TRIGGER trg_cf_tasks_touch BEFORE UPDATE ON demo_cf.cf_tasks FOR EACH ROW EXECUTE FUNCTION demo_cf.cf_tasks_touch();

CREATE TRIGGER trg_content_drafts_touch BEFORE UPDATE ON demo_cf.content_drafts FOR EACH ROW EXECUTE FUNCTION demo_cf.content_drafts_touch();

ALTER TABLE ONLY demo.dataforseo_competitor_keywords
    ADD CONSTRAINT competitor_keywords_competitor_id_fkey FOREIGN KEY (competitor_id) REFERENCES demo.dataforseo_competitor_sources(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo.dataforseo_backlinks_summary
    ADD CONSTRAINT dataforseo_backlinks_summary_competitor_id_fkey FOREIGN KEY (competitor_id) REFERENCES demo.dataforseo_competitor_sources(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo.dataforseo_competitor_keywords_potential
    ADD CONSTRAINT dataforseo_competitor_keywords_potential_competitor_id_fkey FOREIGN KEY (competitor_id) REFERENCES demo.dataforseo_competitor_sources(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo.dataforseo_competitor_visibility_index
    ADD CONSTRAINT dataforseo_competitor_visibility_index_competitor_id_fkey FOREIGN KEY (competitor_id) REFERENCES demo.dataforseo_competitor_sources(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo.dataforseo_keyword_gaps
    ADD CONSTRAINT dataforseo_keyword_gaps_competitor_id_fkey FOREIGN KEY (competitor_id) REFERENCES demo.dataforseo_competitor_sources(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo_cf.cf_agent_runs
    ADD CONSTRAINT cf_agent_runs_task_id_fkey FOREIGN KEY (task_id) REFERENCES demo_cf.cf_tasks(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo_cf.cf_seo_opportunities
    ADD CONSTRAINT cf_seo_opportunities_task_id_fkey FOREIGN KEY (task_id) REFERENCES demo_cf.cf_tasks(id) ON DELETE SET NULL;

ALTER TABLE ONLY demo_cf.cf_task_status_history
    ADD CONSTRAINT cf_task_status_history_task_id_fkey FOREIGN KEY (task_id) REFERENCES demo_cf.cf_tasks(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo_cf.cf_tasks
    ADD CONSTRAINT cf_tasks_opportunity_id_fkey FOREIGN KEY (opportunity_id) REFERENCES demo_cf.cf_seo_opportunities(id) ON DELETE SET NULL;

ALTER TABLE ONLY demo_cf.content_backups
    ADD CONSTRAINT content_backups_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES demo_cf.content_drafts(id);

ALTER TABLE ONLY demo_cf.content_backups
    ADD CONSTRAINT content_backups_task_id_fkey FOREIGN KEY (task_id) REFERENCES demo_cf.cf_tasks(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo_cf.content_drafts
    ADD CONSTRAINT content_drafts_parent_draft_id_fkey FOREIGN KEY (parent_draft_id) REFERENCES demo_cf.content_drafts(id);

ALTER TABLE ONLY demo_cf.content_drafts
    ADD CONSTRAINT content_drafts_task_id_fkey FOREIGN KEY (task_id) REFERENCES demo_cf.cf_tasks(id) ON DELETE CASCADE;

ALTER TABLE ONLY demo_cf.content_optimizations
    ADD CONSTRAINT content_optimizations_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES demo_cf.content_drafts(id);

ALTER TABLE ONLY demo_cf.content_optimizations
    ADD CONSTRAINT content_optimizations_task_id_fkey FOREIGN KEY (task_id) REFERENCES demo_cf.cf_tasks(id) ON DELETE CASCADE;

ALTER TABLE ONLY shared.dataforseo_api_costs
    ADD CONSTRAINT dataforseo_api_costs_tenant_slug_fkey FOREIGN KEY (tenant_slug) REFERENCES shared.tenants(slug) ON DELETE CASCADE;

ALTER TABLE ONLY shared.dataforseo_raw_responses
    ADD CONSTRAINT dataforseo_raw_responses_tenant_slug_fkey FOREIGN KEY (tenant_slug) REFERENCES shared.tenants(slug) ON DELETE CASCADE;

ALTER TABLE ONLY shared.tenant_credentials
    ADD CONSTRAINT tenant_credentials_tenant_slug_fkey FOREIGN KEY (tenant_slug) REFERENCES shared.tenants(slug) ON DELETE CASCADE;

GRANT USAGE ON SCHEMA demo TO dwh_reader;
GRANT USAGE ON SCHEMA demo TO cf_app;
GRANT USAGE ON SCHEMA demo TO cf_review;
GRANT USAGE ON SCHEMA demo TO n8n_app;

GRANT USAGE ON SCHEMA demo_cf TO cf_app;
GRANT USAGE ON SCHEMA demo_cf TO cf_review;
GRANT USAGE ON SCHEMA demo_cf TO n8n_app;

GRANT USAGE ON SCHEMA shared TO cf_app;
GRANT USAGE ON SCHEMA shared TO cf_review;
GRANT USAGE ON SCHEMA shared TO n8n_app;

REVOKE ALL ON FUNCTION shared.apply_template_default_acls(p_slug text) FROM PUBLIC;
GRANT ALL ON FUNCTION shared.apply_template_default_acls(p_slug text) TO cf_review;

REVOKE ALL ON FUNCTION shared.due_alerts() FROM PUBLIC;
GRANT ALL ON FUNCTION shared.due_alerts() TO n8n_app;

REVOKE ALL ON FUNCTION shared.mark_alerts_sent(p_keys jsonb) FROM PUBLIC;
GRANT ALL ON FUNCTION shared.mark_alerts_sent(p_keys jsonb) TO n8n_app;

GRANT SELECT ON TABLE demo.ai_visibility_index TO dwh_reader;
GRANT SELECT ON TABLE demo.ai_visibility_index TO cf_review;
GRANT SELECT ON TABLE demo.ai_visibility_index TO cf_app;

GRANT SELECT ON TABLE demo.audit_findings TO dwh_reader;
GRANT SELECT ON TABLE demo.audit_findings TO cf_app;
GRANT SELECT ON TABLE demo.audit_findings TO cf_review;

GRANT SELECT ON TABLE demo.bing_crawl_stats TO dwh_reader;
GRANT SELECT ON TABLE demo.bing_crawl_stats TO cf_app;
GRANT SELECT ON TABLE demo.bing_crawl_stats TO cf_review;

GRANT SELECT ON TABLE demo.bing_daily TO dwh_reader;
GRANT SELECT ON TABLE demo.bing_daily TO cf_app;
GRANT SELECT ON TABLE demo.bing_daily TO cf_review;

GRANT SELECT ON TABLE demo.bing_pages TO dwh_reader;
GRANT SELECT ON TABLE demo.bing_pages TO cf_app;
GRANT SELECT ON TABLE demo.bing_pages TO cf_review;

GRANT SELECT ON TABLE demo.bing_queries TO dwh_reader;
GRANT SELECT ON TABLE demo.bing_queries TO cf_app;
GRANT SELECT ON TABLE demo.bing_queries TO cf_review;

GRANT SELECT ON TABLE demo.dataforseo_competitor_sources TO dwh_reader;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo.dataforseo_competitor_sources TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_competitor_sources TO cf_app;

GRANT SELECT ON TABLE demo.crawl_pages TO dwh_reader;
GRANT SELECT ON TABLE demo.crawl_pages TO cf_app;
GRANT SELECT ON TABLE demo.crawl_pages TO cf_review;

GRANT SELECT ON TABLE demo.dataforseo_ai_citation_items TO dwh_reader;
GRANT SELECT,INSERT,DELETE ON TABLE demo.dataforseo_ai_citation_items TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_ai_citation_items TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_ai_citations TO dwh_reader;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo.dataforseo_ai_citations TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_ai_citations TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_backlinks_index TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_index TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_index TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_backlinks_lost TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_lost TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_lost TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_backlinks_lost_index TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_lost_index TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_lost_index TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_backlinks_summary TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_summary TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_backlinks_summary TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_competitor_keywords TO dwh_reader;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo.dataforseo_competitor_keywords TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_competitor_keywords TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_competitor_keywords_potential TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_competitor_keywords_potential TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_competitor_keywords_potential TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_competitor_visibility_index TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_competitor_visibility_index TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_competitor_visibility_index TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_keyword_gap_index TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_keyword_gap_index TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_keyword_gap_index TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_keyword_gaps TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_keyword_gaps TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_keyword_gaps TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_keyword_ideas TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_keyword_ideas TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_keyword_ideas TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_keywords TO dwh_reader;
GRANT SELECT,INSERT,DELETE ON TABLE demo.dataforseo_keywords TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_keywords TO cf_app;

GRANT SELECT,USAGE ON SEQUENCE demo.dataforseo_keywords_id_seq TO cf_review;

GRANT SELECT ON TABLE demo.dataforseo_keywords_potential TO dwh_reader;
GRANT SELECT ON TABLE demo.dataforseo_keywords_potential TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_keywords_potential TO cf_app;

GRANT SELECT ON TABLE demo.dataforseo_own_domains TO dwh_reader;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo.dataforseo_own_domains TO cf_review;
GRANT SELECT ON TABLE demo.dataforseo_own_domains TO cf_app;

GRANT SELECT ON TABLE demo.google_ads_campaign_geo TO dwh_reader;
GRANT SELECT ON TABLE demo.google_ads_campaign_geo TO cf_review;
GRANT SELECT ON TABLE demo.google_ads_campaign_geo TO cf_app;

GRANT SELECT ON TABLE demo.google_ads_campaigns TO dwh_reader;
GRANT SELECT ON TABLE demo.google_ads_campaigns TO cf_review;
GRANT SELECT ON TABLE demo.google_ads_campaigns TO cf_app;

GRANT SELECT ON TABLE demo.google_ads_keywords TO dwh_reader;
GRANT SELECT ON TABLE demo.google_ads_keywords TO cf_review;
GRANT SELECT ON TABLE demo.google_ads_keywords TO cf_app;

GRANT SELECT ON TABLE demo.google_ads_paid_organic_overlap TO dwh_reader;
GRANT SELECT ON TABLE demo.google_ads_paid_organic_overlap TO cf_review;
GRANT SELECT ON TABLE demo.google_ads_paid_organic_overlap TO cf_app;

GRANT SELECT ON TABLE demo.gsc_ai_page_metrics TO dwh_reader;
GRANT SELECT ON TABLE demo.gsc_ai_page_metrics TO cf_app;
GRANT SELECT ON TABLE demo.gsc_ai_page_metrics TO cf_review;

GRANT SELECT ON TABLE demo.gsc_page_metrics TO dwh_reader;
GRANT SELECT ON TABLE demo.gsc_page_metrics TO cf_app;
GRANT SELECT ON TABLE demo.gsc_page_metrics TO cf_review;

GRANT SELECT ON TABLE demo.gsc_page_queries TO dwh_reader;
GRANT SELECT ON TABLE demo.gsc_page_queries TO cf_review;
GRANT SELECT ON TABLE demo.gsc_page_queries TO cf_app;

GRANT SELECT ON TABLE demo.matomo_ai_agents_overview TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_ai_agents_overview TO cf_app;
GRANT SELECT ON TABLE demo.matomo_ai_agents_overview TO cf_review;

GRANT SELECT ON TABLE demo.matomo_ai_chatbot_requests TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_ai_chatbot_requests TO cf_app;
GRANT SELECT ON TABLE demo.matomo_ai_chatbot_requests TO cf_review;

GRANT SELECT ON TABLE demo.matomo_ai_page_discrepancy TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_ai_page_discrepancy TO cf_app;
GRANT SELECT ON TABLE demo.matomo_ai_page_discrepancy TO cf_review;

GRANT SELECT ON TABLE demo.matomo_ai_referrals TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_ai_referrals TO cf_app;
GRANT SELECT ON TABLE demo.matomo_ai_referrals TO cf_review;

GRANT SELECT ON TABLE demo.matomo_bot_tracking_overview TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_bot_tracking_overview TO cf_app;
GRANT SELECT ON TABLE demo.matomo_bot_tracking_overview TO cf_review;

GRANT SELECT ON TABLE demo.matomo_goals TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_goals TO cf_app;
GRANT SELECT ON TABLE demo.matomo_goals TO cf_review;

GRANT SELECT ON TABLE demo.matomo_landingpages TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_landingpages TO cf_app;
GRANT SELECT ON TABLE demo.matomo_landingpages TO cf_review;

GRANT SELECT ON TABLE demo.matomo_page_conversions TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_page_conversions TO cf_app;
GRANT SELECT ON TABLE demo.matomo_page_conversions TO cf_review;

GRANT SELECT ON TABLE demo.matomo_page_metrics TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_page_metrics TO cf_app;
GRANT SELECT ON TABLE demo.matomo_page_metrics TO cf_review;

GRANT SELECT ON TABLE demo.matomo_page_performance TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_page_performance TO cf_app;
GRANT SELECT ON TABLE demo.matomo_page_performance TO cf_review;

GRANT SELECT ON TABLE demo.matomo_referrers TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_referrers TO cf_app;
GRANT SELECT ON TABLE demo.matomo_referrers TO cf_review;

GRANT SELECT ON TABLE demo.matomo_visits TO dwh_reader;
GRANT SELECT ON TABLE demo.matomo_visits TO cf_app;
GRANT SELECT ON TABLE demo.matomo_visits TO cf_review;

GRANT SELECT ON TABLE demo.own_visibility_index TO dwh_reader;
GRANT SELECT ON TABLE demo.own_visibility_index TO cf_review;
GRANT SELECT ON TABLE demo.own_visibility_index TO cf_app;

GRANT SELECT ON TABLE demo.shopware_categories TO dwh_reader;
GRANT SELECT ON TABLE demo.shopware_categories TO cf_review;
GRANT SELECT ON TABLE demo.shopware_categories TO cf_app;

GRANT SELECT ON TABLE demo.shopware_pages TO dwh_reader;
GRANT SELECT ON TABLE demo.shopware_pages TO cf_review;
GRANT SELECT ON TABLE demo.shopware_pages TO cf_app;

GRANT SELECT ON TABLE demo.shopware_products TO dwh_reader;
GRANT SELECT ON TABLE demo.shopware_products TO cf_review;
GRANT SELECT ON TABLE demo.shopware_products TO cf_app;

GRANT SELECT ON TABLE demo.shopware_page_briefing TO dwh_reader;
GRANT SELECT ON TABLE demo.shopware_page_briefing TO cf_app;
GRANT SELECT ON TABLE demo.shopware_page_briefing TO cf_review;

GRANT SELECT ON TABLE demo.site_broken_external_link_history TO dwh_reader;
GRANT SELECT ON TABLE demo.site_broken_external_link_history TO cf_app;
GRANT SELECT ON TABLE demo.site_broken_external_link_history TO cf_review;

GRANT SELECT ON TABLE demo.site_broken_external_links TO dwh_reader;
GRANT SELECT ON TABLE demo.site_broken_external_links TO cf_app;
GRANT SELECT ON TABLE demo.site_broken_external_links TO cf_review;

GRANT SELECT ON TABLE demo.site_content_positions TO dwh_reader;
GRANT SELECT ON TABLE demo.site_content_positions TO cf_app;
GRANT SELECT ON TABLE demo.site_content_positions TO cf_review;

GRANT SELECT ON TABLE demo.site_crawl_runs TO dwh_reader;
GRANT SELECT ON TABLE demo.site_crawl_runs TO cf_app;
GRANT SELECT ON TABLE demo.site_crawl_runs TO cf_review;

GRANT SELECT ON TABLE demo.site_filter_url_history TO dwh_reader;
GRANT SELECT ON TABLE demo.site_filter_url_history TO cf_app;
GRANT SELECT ON TABLE demo.site_filter_url_history TO cf_review;

GRANT SELECT ON TABLE demo.site_internal_links TO dwh_reader;
GRANT SELECT ON TABLE demo.site_internal_links TO cf_app;
GRANT SELECT ON TABLE demo.site_internal_links TO cf_review;

GRANT SELECT ON TABLE demo.site_orphan_history TO dwh_reader;
GRANT SELECT ON TABLE demo.site_orphan_history TO cf_app;
GRANT SELECT ON TABLE demo.site_orphan_history TO cf_review;

GRANT SELECT ON TABLE demo.site_pages TO dwh_reader;
GRANT SELECT ON TABLE demo.site_pages TO cf_app;
GRANT SELECT ON TABLE demo.site_pages TO cf_review;

GRANT SELECT ON TABLE demo.site_sd_issues TO dwh_reader;
GRANT SELECT ON TABLE demo.site_sd_issues TO cf_app;
GRANT SELECT ON TABLE demo.site_sd_issues TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.agent_errors TO cf_app;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.agent_errors TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.agent_errors TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.agent_errors_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.agent_errors_id_seq TO n8n_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.agent_errors_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_agent_runs TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.cf_agent_runs TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_agent_runs TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_agent_runs_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_agent_runs_id_seq TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_category_data TO cf_app;
GRANT SELECT,INSERT,UPDATE ON TABLE demo_cf.cf_category_data TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_category_data TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_category_data_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_category_data_id_seq TO n8n_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_category_data_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_competitor_urls TO cf_app;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_competitor_urls TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_competitor_urls TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_competitor_urls_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_competitor_urls_id_seq TO n8n_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_competitor_urls_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_crawl_selectors TO cf_app;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_crawl_selectors TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_crawl_selectors TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_locale_map TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.cf_locale_map TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_locale_map TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_product_data TO cf_app;
GRANT SELECT,INSERT,UPDATE ON TABLE demo_cf.cf_product_data TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_product_data TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_product_data_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_product_data_id_seq TO n8n_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_product_data_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_seo_opportunities TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.cf_seo_opportunities TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_seo_opportunities TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_seo_opportunities_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_seo_opportunities_id_seq TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_task_status_history TO cf_app;
GRANT SELECT,INSERT,UPDATE ON TABLE demo_cf.cf_task_status_history TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_task_status_history TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_task_status_history_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_task_status_history_id_seq TO n8n_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_task_status_history_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_tasks TO cf_app;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_tasks TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_tasks TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_tasks_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_tasks_id_seq TO n8n_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.cf_tasks_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_term_context TO cf_app;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_term_context TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.cf_term_context TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.content_backups TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.content_backups TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.content_backups TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.content_backups_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.content_backups_id_seq TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.content_drafts TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.content_drafts TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.content_drafts TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.content_drafts_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.content_drafts_id_seq TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.content_optimizations TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.content_optimizations TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.content_optimizations TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.content_optimizations_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.content_optimizations_id_seq TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.field_blocklist TO cf_app;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.field_blocklist TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.field_blocklist TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.field_blocklist_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.field_blocklist_id_seq TO n8n_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.field_blocklist_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.field_templates TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.field_templates TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.field_templates TO n8n_app;

GRANT SELECT,USAGE ON SEQUENCE demo_cf.field_templates_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE demo_cf.field_templates_id_seq TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.market_profiles TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.market_profiles TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.market_profiles TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.optimization_impact TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.optimization_impact TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.optimization_impact TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.prompt_texts TO cf_app;
GRANT SELECT,UPDATE ON TABLE demo_cf.prompt_texts TO cf_review;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE demo_cf.prompt_texts TO n8n_app;

GRANT SELECT ON TABLE shared.cf_cron_status TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE shared.dataforseo_api_costs TO cf_app;
GRANT SELECT ON TABLE shared.dataforseo_api_costs TO cf_review;

GRANT SELECT,USAGE ON SEQUENCE shared.dataforseo_api_costs_id_seq TO cf_app;

GRANT SELECT,INSERT ON TABLE shared.dataforseo_raw_responses TO cf_app;
GRANT INSERT ON TABLE shared.dataforseo_raw_responses TO cf_review;

GRANT SELECT,USAGE ON SEQUENCE shared.dataforseo_raw_responses_id_seq TO cf_app;
GRANT SELECT,USAGE ON SEQUENCE shared.dataforseo_raw_responses_id_seq TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE shared.ecb_exchange_rates TO cf_app;
GRANT SELECT ON TABLE shared.ecb_exchange_rates TO cf_review;

GRANT SELECT ON TABLE shared.platform_settings TO n8n_app;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE shared.tenant_credentials TO cf_app;
GRANT SELECT,INSERT,UPDATE ON TABLE shared.tenant_credentials TO cf_review;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE shared.tenants TO cf_app;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE shared.tenants TO cf_review;

ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo GRANT SELECT ON TABLES TO dwh_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo GRANT SELECT ON TABLES TO cf_app;
ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo GRANT SELECT ON TABLES TO cf_review;

ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo_cf GRANT SELECT,USAGE ON SEQUENCES TO cf_app;
ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo_cf GRANT SELECT,USAGE ON SEQUENCES TO cf_review;
ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo_cf GRANT SELECT,USAGE ON SEQUENCES TO n8n_app;

ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo_cf GRANT SELECT,INSERT,DELETE,UPDATE ON TABLES TO cf_app;
ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo_cf GRANT SELECT,UPDATE ON TABLES TO cf_review;
ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA demo_cf GRANT SELECT,INSERT,DELETE,UPDATE ON TABLES TO n8n_app;

-- PostgreSQL database dump complete
