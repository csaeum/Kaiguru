CREATE SCHEMA IF NOT EXISTS demo;

-- Kerntabelle: taegliche VisitsSummary je Domain (joinbar mit gsc_clean ueber sales_channel+date)
CREATE TABLE IF NOT EXISTS demo.matomo_visits (
    sales_channel      text     NOT NULL,
    idsite             integer  NOT NULL,
    date               date     NOT NULL,
    nb_visits          integer,
    nb_uniq_visitors   integer,
    nb_actions         integer,
    bounce_count       integer,
    bounce_rate        numeric,   -- Anteil 0..1 (aus bounce_count/nb_visits berechnet)
    avg_time_on_site   integer,   -- Sekunden
    actions_per_visit  numeric,
    sum_visit_length   integer,   -- Sekunden gesamt
    PRIMARY KEY (sales_channel, date)
);

-- Schritt-2-Tabellen (jetzt leer angelegt, Befuellung folgt spaeter):
-- Kanal-/Referrer-Aufteilung je Tag (Search/Direct/Website/Campaign/Social)
CREATE TABLE IF NOT EXISTS demo.matomo_referrers (
    sales_channel   text     NOT NULL,
    idsite          integer  NOT NULL,
    date            date     NOT NULL,
    referrer_type   text     NOT NULL,
    nb_visits       integer,
    nb_actions      integer,
    PRIMARY KEY (sales_channel, date, referrer_type)
);

-- Top-Einstiegsseiten je Tag (joinbar mit gsc_clean.page)
CREATE TABLE IF NOT EXISTS demo.matomo_landingpages (
    sales_channel   text     NOT NULL,
    idsite          integer  NOT NULL,
    date            date     NOT NULL,
    page            text     NOT NULL,
    entry_visits    integer,
    bounce_rate     numeric,
    PRIMARY KEY (sales_channel, date, page)
);

-- KI-Sichtbarkeit (Issue #138): AI Assistant Channel, Mensch-vs-Agent, Chatbot-Seitenzugriffe
CREATE TABLE IF NOT EXISTS demo.matomo_ai_referrals (
    sales_channel   text     NOT NULL,
    idsite          integer  NOT NULL,
    date            date     NOT NULL,
    assistant_name  text     NOT NULL,  -- z.B. ChatGPT, Copilot, Perplexity
    nb_visits       integer,
    nb_actions      integer,
    PRIMARY KEY (sales_channel, date, assistant_name)
);

CREATE TABLE IF NOT EXISTS demo.matomo_ai_agents_overview (
    sales_channel         text     NOT NULL,
    idsite                integer  NOT NULL,
    date                  date     NOT NULL,
    nb_visits_human       integer,
    nb_actions_human      integer,
    bounce_rate_human     numeric,
    nb_visits_ai_agent    integer,
    nb_actions_ai_agent   integer,
    bounce_rate_ai_agent  numeric,
    PRIMARY KEY (sales_channel, date)
);

-- Seitengenaue KI-Chatbot-Zugriffe (kein JS-Ausfuehrung), Grundlage fuer die
-- datengetriebene Begriffs-/Seiten-Priorisierung in Issue #137
CREATE TABLE IF NOT EXISTS demo.matomo_ai_chatbot_requests (
    sales_channel   text     NOT NULL,
    idsite          integer  NOT NULL,
    date            date     NOT NULL,
    chatbot_name    text     NOT NULL,  -- z.B. ChatGPT
    page_url        text     NOT NULL,
    requests        integer,
    PRIMARY KEY (sales_channel, date, chatbot_name, page_url)
);

-- Einzige Lese-Schnittstelle (analog gsc_clean): stabile, getypte Tagesserie
CREATE OR REPLACE VIEW demo.matomo_clean AS
SELECT
    sales_channel,
    date,
    nb_visits,
    nb_uniq_visitors,
    nb_actions,
    bounce_rate,
    avg_time_on_site,
    actions_per_visit
FROM demo.matomo_visits;
