-- This file is part of Kaiguru.
--
-- (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
--
-- This source file is subject to the GNU Affero General Public License v3
-- that is bundled with this source code in the file LICENSE.
--
-- Baseline: role passwords and the databases of Dify and n8n.
-- The first start of Postgres runs this file without variables, then every block is skipped.
-- Afterwards run it by hand with psql -v <variable>="'<password>'", see docs/setup.md.

\if :{?n8n_app_db_password}
ALTER ROLE n8n_app WITH LOGIN PASSWORD :n8n_app_db_password;
\else
\warn 'n8n_app_db_password is not set, role n8n_app stays without login'
\endif

\if :{?cf_review_password}
ALTER ROLE cf_review WITH LOGIN PASSWORD :cf_review_password;
\else
\warn 'cf_review_password is not set, role cf_review stays without login'
\endif

\if :{?cf_app_password}
ALTER ROLE cf_app WITH LOGIN PASSWORD :cf_app_password;
\else
\warn 'cf_app_password is not set, role cf_app stays without login'
\endif

\if :{?dify_pgvector_password}
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dify_vector') THEN
        CREATE ROLE dify_vector NOLOGIN;
    END IF;
END
$$;
ALTER ROLE dify_vector WITH LOGIN PASSWORD :dify_pgvector_password;
SELECT 'CREATE DATABASE dify_vector OWNER dify_vector'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'dify_vector')
\gexec
\c dify_vector
CREATE EXTENSION IF NOT EXISTS vector;
\c seo_warehouse
\else
\warn 'dify_pgvector_password is not set, role and database dify_vector are skipped'
\endif

\if :{?n8n_db_password}
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'n8n') THEN
        CREATE ROLE n8n NOLOGIN;
    END IF;
END
$$;
ALTER ROLE n8n WITH LOGIN PASSWORD :n8n_db_password;
SELECT 'CREATE DATABASE n8n OWNER n8n'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'n8n')
\gexec
\else
\warn 'n8n_db_password is not set, role and database n8n are skipped'
\endif
