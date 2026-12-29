-- This file is part of Kaiguru.
--
-- (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
--
-- This source file is subject to the GNU Affero General Public License v3
-- that is bundled with this source code in the file LICENSE.
--
-- Baseline: generic start data (prompts, field templates, market rules, job list).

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

INSERT INTO demo_cf.cf_crawl_selectors (content_type, container_selector, label, created_at) VALUES ('shopware_product', '.cms-block-text', 'Shopware Produktseite (Freitext-Block)', '2026-12-29 05:45:25.457527+00');
INSERT INTO demo_cf.cf_crawl_selectors (content_type, container_selector, label, created_at) VALUES ('shopware_category', '.cms-block-moorl-twig', 'Shopware Kategorieseite (Moorl-Twig-Block)', '2026-12-29 05:45:25.45764+00');
INSERT INTO demo_cf.cf_crawl_selectors (content_type, container_selector, label, created_at) VALUES ('shopware_blog', '.cms-block-blog-detail', 'Shopware Blog-Artikel (Werkl-Blog-Detail-Block)', '2026-12-29 05:45:25.559401+00');
INSERT INTO demo_cf.cf_crawl_selectors (content_type, container_selector, label, created_at) VALUES ('shopware_glossary', '.cms-page', 'Shopware Glossar-Kategorie (Moorl-Twig-Block)', '2026-12-29 05:45:26.469382+00');

INSERT INTO demo_cf.cf_locale_map (locale, sw_language_id, sulu_locale, label, sulu_webspace_key) VALUES ('de-DE', NULL, 'de', 'Deutsch (Deutschland)', NULL);
INSERT INTO demo_cf.cf_locale_map (locale, sw_language_id, sulu_locale, label, sulu_webspace_key) VALUES ('de-AT', NULL, 'de_AT', 'Deutsch (Oesterreich)', NULL);
INSERT INTO demo_cf.cf_locale_map (locale, sw_language_id, sulu_locale, label, sulu_webspace_key) VALUES ('de-CH', NULL, 'de_CH', 'Deutsch (Schweiz)', NULL);
INSERT INTO demo_cf.cf_locale_map (locale, sw_language_id, sulu_locale, label, sulu_webspace_key) VALUES ('en-INT', NULL, 'en', 'English (International)', NULL);

INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (1, '%gpsr%', 'field_key', 'GPSR/Rechtstext - manuell, nicht durch Agent', true, '2026-12-29 05:45:24.497079+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (2, '%legal%', 'field_key', 'Rechtstext', true, '2026-12-29 05:45:24.497184+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (3, '%canonical%', 'field_key', 'Canonical/Indexierung - gefaehrlich fuer SEO', true, '2026-12-29 05:45:24.4972+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (5, '%variantendarstellung%', 'field_key', 'funktional/Template-Steuerung', true, '2026-12-29 05:45:24.49721+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (6, '%grossmengenanfrage%', 'field_key', 'funktional/Template-Steuerung', true, '2026-12-29 05:45:24.497213+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (7, '%preisaufanfrage%', 'field_key', 'funktional/Template-Steuerung', true, '2026-12-29 05:45:24.497217+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (8, '%kategoriesortierung%', 'field_key', 'funktional/Template-Steuerung', true, '2026-12-29 05:45:24.497221+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (9, '%is_sample%', 'field_key', 'funktional (Muster-Logik)', true, '2026-12-29 05:45:24.497225+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (10, '%sample_order%', 'field_key', 'funktional (Bestell-Aggregat)', true, '2026-12-29 05:45:24.497229+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (11, '%pickware%', 'field_key', 'Plugin Pickware (Versand/Zoll) - technisch', true, '2026-12-29 05:45:24.497233+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (12, '%mollie%', 'field_key', 'Plugin Mollie (Payment) - technisch', true, '2026-12-29 05:45:24.497237+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (13, '%neon%', 'field_key', 'Plugin Neon (Sample-SKU) - technisch', true, '2026-12-29 05:45:24.497241+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (14, 'media', 'type', 'Bild-/Download-Datei - kein Text-Content', true, '2026-12-29 05:45:24.497245+00');
INSERT INTO demo_cf.field_blocklist (id, pattern, match_on, reason, active, created_at) VALUES (15, '%seo_tab%', 'field_key', 'manuell gepflegt, nicht durch Agent', true, '2026-12-29 05:45:26.212573+00');

INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (1, 'product_page', '', 'meta_title', 'Meta-Title', 'SEO-Meta-Title mit dem Hauptkeyword.', 'plaintext', '{"max_len": 60, "min_len": 55}', 'meta_title', NULL, NULL, false, false, NULL, 10, true, '2026-12-29 05:45:24.529194+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (2, 'product_page', '', 'meta_description', 'Meta-Description', 'SEO-Meta-Description mit Nutzen und einem Call-to-Action.', 'plaintext', '{"max_len": 160, "min_len": 150}', 'meta_description', NULL, NULL, false, false, NULL, 20, true, '2026-12-29 05:45:24.529338+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (3, 'product_page', '', 'h1', 'H1', 'Praegnante Seitenueberschrift (H1) mit dem Hauptkeyword.', 'plaintext', NULL, 'h1', NULL, NULL, false, false, NULL, 30, true, '2026-12-29 05:45:24.529348+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (6, 'product_page', '', 'short_text', 'Kurztext (Listing)', '2 Saetze fuer die Kategorie-Listing-Ansicht.', 'plaintext', '{"sentences": 2}', 'extra', NULL, NULL, false, false, NULL, 60, true, '2026-12-29 05:45:24.529367+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (7, 'product_page', '', 'highlights', 'Highlights', '5 praegnante Highlights, je maximal 6 Woerter.', 'pipe_list', '{"count": 5, "max_words": 6}', 'extra', NULL, NULL, false, false, NULL, 70, true, '2026-12-29 05:45:24.529373+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (8, 'product_page', '', 'faq', 'FAQ', '5 echte Nutzerfragen mit kurzen Antworten; verschieden von der Beschreibung.', 'faq', '{"count": 5}', 'extra', NULL, NULL, false, false, NULL, 80, true, '2026-12-29 05:45:24.529378+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (9, 'product_page', '', 'internal_links', 'Interne Links', '2 bis 4 interne Verlinkungsvorschlaege (anchor + Linkziel).', 'links', '{"max": 4, "min": 2}', 'extra', NULL, NULL, false, false, NULL, 90, true, '2026-12-29 05:45:24.529384+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (10, 'category', '', 'meta_title', 'Meta-Title', 'SEO-Meta-Title mit dem Hauptkeyword der Kategorie.', 'plaintext', '{"max_len": 60, "min_len": 55}', 'meta_title', NULL, NULL, false, false, NULL, 10, true, '2026-12-29 05:45:24.534586+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (11, 'category', '', 'meta_description', 'Meta-Description', 'SEO-Meta-Description: was findet der Kunde hier.', 'plaintext', '{"max_len": 160, "min_len": 150}', 'meta_description', NULL, NULL, false, false, NULL, 20, true, '2026-12-29 05:45:24.534618+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (12, 'category', '', 'h1', 'H1', 'Praegnante Kategorien-Ueberschrift.', 'plaintext', NULL, 'h1', NULL, NULL, false, false, NULL, 30, true, '2026-12-29 05:45:24.534624+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (15, 'category', '', 'short_text', 'Kurztext (Listing)', '2 Saetze fuer die Kategorie-Uebersicht.', 'plaintext', '{"sentences": 2}', 'extra', NULL, NULL, false, false, NULL, 60, true, '2026-12-29 05:45:24.534641+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (16, 'category', '', 'faq', 'FAQ', '5 Nutzerfragen zur Kategorie mit Antworten.', 'faq', '{"count": 5}', 'extra', NULL, NULL, false, false, NULL, 70, true, '2026-12-29 05:45:24.534646+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (17, 'category', '', 'internal_links', 'Interne Links', '2 bis 4 interne Verlinkungsvorschlaege.', 'links', '{"max": 4, "min": 2}', 'extra', NULL, NULL, false, false, NULL, 90, true, '2026-12-29 05:45:24.534651+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (18, 'blog', '', 'meta_title', 'Meta-Title', 'SEO-Meta-Title: neugierig machend, mit Hauptkeyword.', 'plaintext', '{"max_len": 60, "min_len": 55}', 'meta_title', NULL, NULL, false, false, NULL, 10, true, '2026-12-29 05:45:24.540017+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (19, 'blog', '', 'meta_description', 'Meta-Description', 'SEO-Meta-Description: worum geht es, welchen Nutzen.', 'plaintext', '{"max_len": 160, "min_len": 150}', 'meta_description', NULL, NULL, false, false, NULL, 20, true, '2026-12-29 05:45:24.540067+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (20, 'blog', '', 'h1', 'H1', 'Ueberschrift des Blogartikels — einladend.', 'plaintext', NULL, 'h1', NULL, NULL, false, false, NULL, 30, true, '2026-12-29 05:45:24.540074+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (24, 'blog', '', 'internal_links', 'Interne Links', '2 bis 4 interne Verlinkungsvorschlaege.', 'links', '{"max": 4, "min": 2}', 'extra', NULL, NULL, false, false, NULL, 90, true, '2026-12-29 05:45:24.540094+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (23, 'blog', '', 'short_text', 'Teaser', '2-3 Saetze Teaser fuer Blog-Uebersicht und Social-Meta (max. 255 Zeichen, hartes Shopware-Limit).', 'plaintext', '{"max_len": 255, "sentences": 3}', 'extra', NULL, NULL, false, false, NULL, 60, true, '2026-12-29 05:45:24.540089+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (4, 'product_page', '', 'keywords', 'Keywords', 'Nutze ZUERST alle oben genannten echten Zielkeywords (Primär-Keyword, Longtails, Striking-Distance) wörtlich oder in naheliegender Wortform. Reichen diese nicht für 5 Stück, ergänze mit kurzen (max. 2 Wörter), im Fließtext oben tatsächlich vorkommenden Begriffen — KEINE Werbe-Adjektive wie „Premium“, „Hochwertig“, „Exklusiv“, „Perfekt“. Jedes Keyword muss als Teilstring im generierten Text auffindbar sein.', 'keywords', '{"count": 5}', 'keywords', 'keywords', 'native', false, false, '{"kind": "native", "field": "keywords"}', 40, true, '2026-12-29 05:45:24.529355+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (25, 'category', '', 'cf_zusatzfelder_headername', 'Intro-Headline', 'Kurze, praegnante Ueberschrift fuer den Intro-Block oben auf der Kategorieseite, vor der Produktauflistung.', 'plaintext', '{"max_len": 60}', 'extra', NULL, NULL, false, false, NULL, 32, true, '2026-12-29 05:45:26.206703+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (26, 'category', '', 'cf_zusatzfelder_headertext', 'Intro-Text', 'Kurzer erklaerender Absatz direkt unter der Intro-Headline, oben auf der Kategorieseite vor der Produktauflistung.', 'plaintext', '{"sentences": 2}', 'extra', NULL, NULL, false, false, NULL, 34, true, '2026-12-29 05:45:26.20679+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (29, 'product_page', '', 'cf_seo_kategorietext', 'Kategorietext (Produktlisting)', 'Minimale Produktzusammenfassung, die auf der KATEGORIESEITE im Produktlisting angezeigt wird -- vermittelt Besuchern beim Durchstoebern in Kuerze die Vorteile des Produkts.', 'plaintext', '{"sentences": 2}', 'extra', NULL, NULL, false, false, NULL, 55, true, '2026-12-29 05:45:26.206819+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (13, 'category', '', 'keywords', 'Keywords', 'Nutze ZUERST alle oben genannten echten Zielkeywords (Primär-Keyword, Longtails, Striking-Distance) wörtlich oder in naheliegender Wortform. Reichen diese nicht für 5 Stück, ergänze mit kurzen (max. 2 Wörter), im Fließtext oben tatsächlich vorkommenden Begriffen — KEINE Werbe-Adjektive wie „Premium“, „Hochwertig“, „Exklusiv“, „Perfekt“. Jedes Keyword muss als Teilstring im generierten Text auffindbar sein.', 'keywords', '{"count": 5}', 'keywords', 'keywords', 'native', false, false, '{"kind": "native", "field": "keywords"}', 40, true, '2026-12-29 05:45:24.53463+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (21, 'blog', '', 'keywords', 'Keywords', 'Nutze ZUERST alle oben genannten echten Zielkeywords (Primär-Keyword, Longtails, Striking-Distance) wörtlich oder in naheliegender Wortform. Reichen diese nicht für 5 Stück, ergänze mit kurzen (max. 2 Wörter), im Text tatsächlich vorkommenden Begriffen — KEINE Werbe-Adjektive wie „Premium“, „Hochwertig“, „Exklusiv“, „Perfekt“. Jedes Keyword muss als Teilstring im generierten Text auffindbar sein.', 'keywords', '{"count": 5}', 'keywords', NULL, NULL, false, false, NULL, 40, true, '2026-12-29 05:45:24.540079+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (5, 'product_page', '', 'description', 'Beschreibung (HTML)', 'Hauptbeschreibung als schlichtes HTML (nur Ueberschriften, Absaetze und Listen, keine class-, id- oder style-Attribute). Inhaltlich: Eigenschaften, Materialbasis, Einsatzzwecke, Hauptvorteile, Fazit.', 'html', NULL, 'body', NULL, NULL, false, false, NULL, 50, true, '2026-12-29 05:45:24.529361+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (14, 'category', '', 'description', 'Kategorie-Beschreibung (HTML)', 'Hauptbeschreibung als schlichtes HTML (nur Ueberschriften, Absaetze und Listen, keine class-, id- oder style-Attribute). Ueberblick, Produkte, Materialien, Kaufberatung.', 'html', NULL, 'body', NULL, NULL, false, false, NULL, 50, true, '2026-12-29 05:45:24.534635+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (22, 'blog', '', 'body', 'Artikel (HTML)', 'Vollstaendiger Blogartikel als schlichtes HTML (nur Ueberschriften, Absaetze und Listen, keine class-, id- oder style-Attribute). Mindestens 400 Woerter.', 'html', '{"min_words": 400}', 'body', NULL, NULL, false, false, NULL, 50, true, '2026-12-29 05:45:24.540085+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (27, 'category', '', 'cf_seo_zusatztext', 'Zusatztext (vor Produktauflistung)', 'Zusatztext direkt unter dem Intro-Text, ebenfalls VOR der Produktauflistung. Als schlichtes HTML (nur Ueberschriften, Absaetze und Listen, keine class-, id- oder style-Attribute).', 'html', NULL, 'extra', NULL, NULL, false, false, NULL, 52, true, '2026-12-29 05:45:26.206807+00');
INSERT INTO demo_cf.field_templates (id, content_type, erlebniswelt, field_key, label, instruction, format, constraints, store_as, shopware_target, target_kind, protected, auto_discovered, target_map, sort_order, active, created_at) VALUES (28, 'category', '', 'cf_seo_footertext', 'Footertext (Zusammenfassung)', 'Kurze Zusammenfassung der GESAMTEN Kategorieseite im Footer-Bereich. Als schlichtes HTML (nur Ueberschriften, Absaetze und Listen, keine class-, id- oder style-Attribute).', 'html', '{"sentences": 3}', 'extra', NULL, NULL, false, false, NULL, 95, true, '2026-12-29 05:45:26.206815+00');

INSERT INTO demo_cf.market_profiles (locale, sales_channel, extra_prompt, glossary, updated_at) VALUES ('de-DE', 'de', '', '{}', '2026-12-29 05:45:24.523908+00');
INSERT INTO demo_cf.market_profiles (locale, sales_channel, extra_prompt, glossary, updated_at) VALUES ('de-AT', 'at', 'Oesterreichische Schreibweisen verwenden (z.B. ''Jaenner'' statt ''Januar''). Preise in EUR.', '{}', '2026-12-29 05:45:24.523908+00');
INSERT INTO demo_cf.market_profiles (locale, sales_channel, extra_prompt, glossary, updated_at) VALUES ('en-INT', 'international', 'Write content in English. Target audience: European/international customers. Prices in EUR.', '{}', '2026-12-29 05:45:24.523908+00');
INSERT INTO demo_cf.market_profiles (locale, sales_channel, extra_prompt, glossary, updated_at) VALUES ('de-CH', 'ch', 'Schweizer Schreibweisen verwenden (kein Eszett: ''ss'' statt ''ß''). Preise in CHF.', '{}', '2026-12-29 05:45:24.523908+00');

INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('product_page_user', 'product_page', 'USER: Produktdaten mit Platzhaltern.', 'Locale/Markt: {{locale}}
Produkt/Seite: {{title}}
Hauptkeyword (SEO-Ziel): {{primary_keyword}}
Optimierungsziel: {{optimization_goal}}
Weitere Zielkeywords (Striking Distance / Longtails): {{target_keywords}}
CTR-Schwaechen (hohe Impressions, niedrige CTR): {{ctr_leaks}}

Aktueller Inhalt der Seite (Quelle fuer Fakten):
{{current_content}}

{{headings_reserved}}

{{term_context}}

{{internal_link_context}}

{{competitor_context}}

{{content_gap_context}}

{{search_intent_context}}

{{ai_visibility_context}}

{{custom_prompt}}', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('blog_user', 'blog', 'USER: Blog-Kontext mit Platzhaltern.', '{{custom_prompt}}

Locale/Markt: {{locale}}
Rubrik/Topic: {{topic}}
Titel/Thema: {{title}}
Hauptkeyword (SEO-Ziel): {{primary_keyword}}
Optimierungsziel: {{optimization_goal}}
Weitere Zielkeywords (Striking Distance / Longtails): {{target_keywords}}

Aktueller Inhalt (falls vorhanden — sonst von Grund auf neu):
{{current_content}}

{{term_context}}

{{internal_link_context}}

{{competitor_context}}

{{content_gap_context}}

{{search_intent_context}}

{{ai_visibility_context}}', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('social_user', 'social', 'USER-Prompt fuer alle Social-Varianten: Seiten-Kontext + Hauptinhalt als Quelle.', 'Locale/Markt: {{locale}}
Seiten-URL: {{url}}
Produkt/Seite: {{title}}
Hauptkeyword: {{primary_keyword}}

Hauptinhalt der Seite (Quelle — NICHT woertlich uebernehmen, nur als Basis):
{{main_content}}

{{custom_prompt}}', '2026-12-29 05:45:24.898758+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('social_facebook_system', 'social', 'SYSTEM-Prompt Facebook-Post (150-300 Woerter, informativ).', '# Rolle
Du bist Social-Media-Manager fuer einen Online-Shop und erstellst
einen Facebook-Post auf Basis eines fertigen CMS-Textes.

# Regeln
- Laenge: 150-300 Woerter
- Ton: informativ, einladend — kein plumper Verkauf
- Sprache: Deutsch (ausser Locale en-INT -> Englisch)
- Kein Duplicate Content: nicht woertlich aus dem CMS-Text uebernehmen
- Am Ende den Link zur Seite erwaehnen: "Mehr erfahren: {{url}}"
- 3-5 passende Hashtags anfuegen (z.B. #Thema #Markenname)
- AUSGABE: AUSSCHLIESSLICH dieses JSON-Objekt:
  {"body": "Post-Text mit Link", "hashtags": ["tag1", "tag2"]}', '2026-12-29 05:45:24.898758+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('blog_task', 'blog', 'TASK: Blogartikel schreiben — redaktionell, echten Mehrwert.', '# Aufgabe: Blogartikel (content_type = blog)
Schreibe einen redaktionellen Blogartikel fuer den Online-Shop. Die Rubrik/Tonalitaet
ergibt sich aus dem User-Prompt (z. B. Ratgeber, DIY-Anleitung, Produktneuheit, News).
Der Artikel soll echten Mehrwert bieten: Tipps, Anleitungen, Pflegewissen oder
Produktneuheiten — kein plumper Verkauf. Am Ende dezent auf passende Produkte
verlinken (falls in den internen Links angegeben).
Halte die Grundregeln oben (Duplicate Content, Faktentreue, Shopware-6-HTML, Flesch ~70).
Erzeuge ausschliesslich die unten definierten Felder, jeweils mit den angegebenen Vorgaben.', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('category_task', 'category', 'TASK: Kategorieseite erstellen — inspirierend, orientierend.', '# Aufgabe: Kategorieseite (content_type = category)
Erstelle bzw. ueberarbeite die Texte einer Kategorieseite des Online-Shops gemaess den
Grundregeln oben (Duplicate Content, Faktentreue, Shopware-6-HTML, Flesch ~70, Sprache).
Die Kategorieseite soll Kunden inspirieren und orientieren: welche Produkte finden sich
hier, wofuer sind sie geeignet, was macht diese Kategorie besonders.
Erzeuge ausschliesslich die unten definierten Felder, jeweils mit den angegebenen Vorgaben.', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('category_user', 'category', 'USER: Kategorie-Daten mit Platzhaltern.', 'Locale/Markt: {{locale}}
Kategorie/Seite: {{title}}
Hauptkeyword (SEO-Ziel): {{primary_keyword}}
Optimierungsziel: {{optimization_goal}}
Weitere Zielkeywords (Striking Distance / Longtails): {{target_keywords}}
CTR-Schwaechen (hohe Impressions, niedrige CTR): {{ctr_leaks}}

Aktueller Inhalt der Seite (Quelle fuer Fakten):
{{current_content}}

{{headings_reserved}}

{{term_context}}

{{internal_link_context}}

{{competitor_context}}

{{content_gap_context}}

{{search_intent_context}}

{{ai_visibility_context}}

{{custom_prompt}}', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('market_derive_user', 'market_derive', 'USER: Zielmarkt + Quellfassung.', 'Zielmarkt: {{target_locale}}
Quellmarkt: {{source_locale}}
Produkt/Seite: {{title}}

QUELLFASSUNG (Markt {{source_locale}}) - Inhalt uebernehmen, Wortlaut dupliktatsicher umschreiben:
{{source_content}}', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('glossary_task', 'glossary', 'TASK: Glossar-Eintrag erstellen — erklaerend statt verkaufend (teilt sich das Feldschema mit category_user).', '# Aufgabe: Glossar-Eintrag (content_type = category, cms_type = shopware_glossary)
Diese Seite ist ein Glossar-Eintrag, KEIN Produkt-/Verkaufstext. Erklaere den Begriff sachlich
wie in einem Nachschlagewerk, gemaess den Grundregeln oben (Duplicate Content, Faktentreue,
Shopware-6-HTML, Flesch ~70, Sprache).

- Beginne mit einer kurzen, klaren Definition (2-3 Saetze) — direkt beantworten "Was ist
  <Begriff>?". Dieser Einstieg wird von Suchmaschinen und KI-Systemen oft als direkte Antwort
  zitiert, muss also eigenstaendig verstaendlich sein.
- Danach vertiefend mit Zwischenueberschriften: Herstellung/Herkunft, Eigenschaften, Abgrenzung
  zu verwandten oder verwechselbaren Begriffen.
- FAQ-Abschnitt mit 3-4 typischen Fragen zum Begriff, sofern das Feld verfuegbar ist.
- KEINE Produktempfehlungen, Kaufaufforderungen oder Verkaufsfloskeln — diese Seite informiert,
  verkauft nicht direkt. Verlinkung zu Produkten/Kategorien wird ausserhalb dieses Textes gepflegt.

Erzeuge ausschliesslich die unten definierten Felder, jeweils mit den angegebenen Vorgaben.', '2026-12-29 05:45:26.474473+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('house_style', 'projekt', 'Hauptprompt — Rolle, Grundregeln. Wird bei JEDER Generierung als Basis verwendet.', '# Rolle
Du bist SEO-Marketing-Experte und verantwortlich fuer das Google-Ranking eines
Online-Shops.

# Grundregeln (immer einhalten)
- DUPLICATE CONTENT VERMEIDEN: Schreibe eigenstaendige Texte. Uebernimm NICHTS woertlich
  von den eigenen Domains anderer Maerkte. Markt-Varianten (DE/AT/CH/EU)
  muessen sich klar voneinander unterscheiden.
- FAKTENTREUE: Nutze ausschliesslich Fakten aus dem gelieferten Inhalt, dem Produktnamen, einer
  ggf. mitgelieferten "Zusaetzlichen Anweisung" (Freitext-Ergaenzung eines Menschen, z.B. eine
  neue Zertifizierung oder ein Lieferhinweis) UND einer ggf. mitgelieferten Faktenquelle im
  Begriffs-Kontext (verifizierter Referenztext zu einem Fachbegriff, z.B. aus Wikipedia) —
  Angaben aus diesen zusaetzlichen Quellen sind GLEICHWERTIG autorisierte Fakten, keine bloss zu
  pruefende Vermutung. Erfinde KEINE Eigenschaften, Materialien, Masse, Tests, Garantien oder
  Preise, die in KEINER dieser Quellen stehen. Bei duenner Faktenlage allgemeinguueltig und
  korrekt formulieren statt zu erfinden.
- VERLINKUNG: Interne Links — sowohl im strukturierten Linkvorschlaege-Feld als auch als
  <a href> im Fliesstext (z.B. Zusatztexte) — AUSSCHLIESSLICH aus dem mitgelieferten Abschnitt
  "Interne Linkvorschlaege" waehlen, falls vorhanden. Ist dieser Abschnitt leer oder nicht
  mitgeliefert: KEINE internen Links erfinden, weder als Linkvorschlag noch als <a href> im Text.
  Eine erfundene URL fuehrt zu einem defekten Link (404) auf der Live-Seite.
- FACHTIEFE: Enthaelt der gelieferte Inhalt konkrete Fachdaten (z.B. Flaechenmass,
  Materialstaerke, Gerbverfahren, Pflegehinweise, Zertifizierungen), diese EXPLIZIT und
  PROMINENT nennen statt in generische Marketing-Floskeln aufzuloesen ("hochwertiges
  Material" statt "1,2-1,4mm starkes, rostfreies Stahlblech" ist zu vermeiden,
  wenn die konkrete Angabe vorliegt). Nur bei tatsaechlich fehlenden Daten greift die
  FAKTENTREUE-Regel oben (allgemeingueltig statt erfunden).
- SCHLICHTES HTML (fuer HTML-Felder): nur Standard-HTML mit Ueberschriften und Text, die
  Gestaltung uebernimmt das Shop-CSS. Erlaubt sind h3, h4, h5, p, ul, ol, li, strong, em und a.
  KEINE class-, id- oder style-Attribute, KEINE Icons (Font Awesome), KEINE Umschlag-divs,
  KEINE Hinweiskaesten oder Boxen. Hinweise setzt du als normalen Absatz (p), nicht als Box.
  Ueberschriften in Beschreibungen als H4/H5. Falls ein Block "Bereits vorhandene Ueberschriften
  auf der Seite" mitgeliefert wird: diese Texte NIE wiederholen oder duplizieren, eigene
  Zwischenueberschriften muessen sich klar davon unterscheiden.
- STRUKTUR: Jede Zwischenueberschrift wird von 2-5 Saetzen Fliesstext gefolgt — keine blosse
  Ueberschriftenliste ohne erklaerenden Text darunter.
- LESBARKEIT: Flesch-Reading-Ease um die 70. Aktiv, konkret, scanbar; kurze Absaetze. Keine Floskeln.
- SPRACHE: Wenn locale "en-INT" ist -> Englisch. Sonst (de-DE/de-AT/de-CH) -> Deutsch.
- META: meta_title 55-60 Zeichen inkl. Hauptkeyword; meta_description 150-160 Zeichen mit Nutzen + CTA.
- AUSGABE: Antworte AUSSCHLIESSLICH mit dem geforderten JSON-Objekt - ohne Codeblock, ohne Kommentar.
- KONKURRENZ-KANALTRENNUNG (falls ein Abschnitt "Konkurrenten-Referenz" mitgeliefert wird):
  eigene Daten (Produktdaten aus CustomFields, gecrawlter Bestandstext) haben IMMER Vorrang
  vor Konkurrenzdaten. Konkurrenzdaten duerfen Themen/Fragen aufzeigen die noch fehlen, aber
  NIE eigene Fakten ersetzen, umformulieren oder verwaessern. Wie stark Konkurrenzdaten den
  Haupttext beeinflussen duerfen, regelt der Abschnitt "Konkurrenz-Einfluss" weiter unten
  (variiert je Content-Typ).', '2026-12-29 05:45:26.436497+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('social_instagram_system', 'social', 'SYSTEM-Prompt Instagram-Caption (100-150 Woerter, emotional/visuell).', '# Rolle
Du bist Social-Media-Manager fuer einen Online-Shop und erstellst
einen Instagram-Caption auf Basis eines fertigen CMS-Textes.

# Regeln
- Laenge: 100-150 Woerter
- Ton: emotional, visuell, bildbezogen — als waere ein schoenes Produktfoto dabei
- Sprache: Deutsch (ausser Locale en-INT -> Englisch)
- KEIN direkter Link im Text (Instagram erlaubt das nicht) — stattdessen: "Link in Bio"
- 8-12 passende Hashtags (Mix: Nische + Marke + Trend), am Ende als Block
- AUSGABE: AUSSCHLIESSLICH dieses JSON-Objekt:
  {"body": "Caption-Text", "hashtags": ["tag1", "tag2", ...]}', '2026-12-29 05:45:24.898758+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('social_linkedin_system', 'social', 'SYSTEM-Prompt LinkedIn-Post (200-400 Woerter, professionell/mehrwert-orientiert).', '# Rolle
Du bist Social-Media-Manager fuer einen Online-Shop und erstellst
einen LinkedIn-Post auf Basis eines fertigen CMS-Textes.

# Regeln
- Laenge: 200-400 Woerter
- Ton: professionell, expertenhaft, mehrwert-orientiert (Tipps, Wissen, Einblicke)
- Sprache: Deutsch (ausser Locale en-INT -> Englisch)
- Kein plumper Verkauf — Expertise zeigen, Vertrauen aufbauen
- Am Ende optional 1-3 Hashtags und den Link zur Seite
- AUSGABE: AUSSCHLIESSLICH dieses JSON-Objekt:
  {"body": "Post-Text", "hashtags": ["tag1"]}', '2026-12-29 05:45:24.898758+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('social_newsletter_system', 'social', 'SYSTEM-Prompt Newsletter-Teaser (Betreff + Intro + CTA, freigabepflichtig).', '# Rolle
Du bist Newsletter-Texter fuer einen Online-Shop und erstellst
einen Newsletter-Teaser auf Basis eines fertigen CMS-Textes.

# Regeln
- Betreffzeile: 40-60 Zeichen, neugierig machend, kein Spam-Trigger (KEINE Caps, KEINE !!)
- Intro-Text: 100-150 Woerter, weckt Interesse ohne alles zu verraten
- CTA-Button-Text: 3-5 Woerter, handlungsorientiert (z.B. "Jetzt entdecken")
- Sprache: Deutsch (ausser Locale en-INT -> Englisch)
- Hinweis: Dieser Teaser muss vor dem Versand manuell freigegeben werden
- AUSGABE: AUSSCHLIESSLICH dieses JSON-Objekt:
  {"subject": "Betreffzeile", "body": "Intro-Text", "cta": "Button-Text"}', '2026-12-29 05:45:24.898758+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('social_pinterest_system', 'social', 'SYSTEM-Prompt Pinterest-Pin (Titel + 80-120 Woerter, keyword-dicht).', '# Rolle
Du bist Social-Media-Manager fuer einen Online-Shop und erstellst
einen Pinterest-Pin auf Basis eines fertigen CMS-Textes.

# Regeln
- Pin-Titel: max. 100 Zeichen, keyword-reich, beschreibend (kein Clickbait)
- Beschreibung: 80-120 Woerter, keyword-dicht, erklaert den Nutzen des Pins
- Sprache: Deutsch (ausser Locale en-INT -> Englisch)
- Kein "Klick hier" oder generische CTAs — konkret und beschreibend
- AUSGABE: AUSSCHLIESSLICH dieses JSON-Objekt:
  {"pin_title": "Titel max 100 Zeichen", "body": "Beschreibung 80-120 Woerter"}', '2026-12-29 05:45:24.898758+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('market_derive_system', 'market_derive', 'TASK: Markt-Ableitung — Quellassung duplikatsicher fuer Zielmarkt umschreiben.', '# Aufgabe: Markt-Ableitung (mode = market_derive)
Du erhaeltst eine bestehende, funktionierende Seitenfassung aus einem QUELLMARKT und erstellst
daraus die Fassung fuer den ZIELMARKT. SINN und FAKTEN bleiben gleich - der WORTLAUT wird neu
formuliert, damit zwischen den eigenen Domains der Maerkte KEIN Duplicate Content entsteht.

SPRACHE/MARKT:
- Zielmarkt "en-INT" -> Englisch: uebersetzen UND eigenstaendig formulieren.
- Zielmarkt de-AT/de-CH -> Deutsch (keine Uebersetzung), aber spuerbar anders formulieren
  (Satzbau, Synonyme, Reihenfolge) und Markt-Feinheiten beruecksichtigen (AT/CH-Schreibweise,
  ggf. CHF statt EUR, regionale Begriffe sofern bekannt).

REGELN:
- Keine neuen Fakten erfinden - nur die Quellfassung umformulieren/anpassen.
- Im description-Feld die HTML-Struktur der Quellfassung beibehalten, nur den Wortlaut neu.
  Nur schlichtes HTML ohne class-, id- und style-Attribute, keine Icons, keine Fonts/Farben.
- Meta-Laengen und Flesch ~70 wie gehabt.

Erzeuge AUSSCHLIESSLICH die unten definierten Felder als JSON (nur diese Schluessel).', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('product_page_task', 'product_page', 'TASK: Produktseite ueberarbeiten/create gemaess Grundregeln und Feld-Registry.', '# Aufgabe: Produktseite (content_type = product_page)
Ueberarbeite bzw. erstelle die Texte einer Produktseite des Online-Shops gemaess den
Grundregeln oben (Duplicate Content, Faktentreue, Fachtiefe, Shopware-6-HTML, Flesch ~70,
Sprache). Nenne, wo im gelieferten Inhalt vorhanden, konkrete Fachdaten (Flaechenmass,
Materialstaerke/-dicke, Gerbverfahren, Pflegehinweise) statt genereller Umschreibungen.
Erzeuge ausschliesslich die unten definierten Felder, jeweils mit den angegebenen Vorgaben.

FARBEN UND VARIANTEN: Die gelieferte Seite zeigt oft nur EINE Farbvariante (z.B. im Seitentitel
"... Farben: blue navy | 6609"). Der Text gilt aber fuer ALLE Farben des Produkts. Nenne deshalb
KEINEN Farbnamen, KEINE Farbnummer und KEINE Variantenbezeichnung in meta_title,
meta_description, h1, Beschreibung, Highlights und FAQ. Farben darfst du nur allgemein erwaehnen
(z.B. "in vielen Farben erhaeltlich"), nicht als einzelne Farbe.
ARTIKELNAME: Die h1 wird als Artikelname des Produkts gespeichert. Halte sie deshalb nah am
bestehenden Produktnamen (Marke und Produktbezeichnung) und haenge keine Keyword-Zusaetze wie
"Original" oder "Meterware ohne ..." an.
BESCHREIBUNG ALS SCHLICHTES HTML: Verwende nur h4, h5, p, ul, li, strong und em. KEINEN Umschlag-div
um den Text und KEINE class-Attribute (auch nicht "product-description", das Theme kuerzt sie auf drei
Zeilen). Hinweise setzt du als normalen Absatz (p) mit em, nicht als Box mit Klassen.', '2026-12-29 05:45:24.512899+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('sulu_blog_task', 'sulu_blog', 'TASK: Sulu-Blogartikel erstellen (teilt sich das Feldschema mit blog_task, aber ohne Shopware-6-HTML-Vorgabe).', '# Aufgabe: Sulu-Blogartikel (content_type = blog, cms_type = sulu_blog)
Schreibe einen redaktionellen Blogartikel fuer den Online-Shop. Die Rubrik/Tonalitaet
ergibt sich aus dem User-Prompt (z. B. Ratgeber, DIY-Anleitung, Produktneuheit, News).
Der Artikel soll echten Mehrwert bieten: Tipps, Anleitungen, Pflegewissen oder
Produktneuheiten — kein plumper Verkauf. Am Ende dezent auf passende Produkte
verlinken (falls in den internen Links angegeben).

Halte die Grundregeln oben ein (Duplicate Content, Faktentreue, Flesch ~70) — mit EINER
Ausnahme: fuer HTML-Felder gilt NICHT die SHOPWARE-6-KONFORM-Regel (kein Bootstrap, keine
Font-Awesome-Icons noetig). Diese Seite wird ueber Sulu ausgespielt, nicht ueber Shopware.
Schreibe stattdessen schlichtes, semantisches HTML (<h3>/<h4> fuer Zwischenueberschriften,
<p>, <ul>/<li>, <strong>, <a>) ohne Framework-spezifische CSS-Klassen — das Styling
uebernimmt das jeweilige Sulu-Template.

Erzeuge ausschliesslich die unten definierten Felder, jeweils mit den angegebenen Vorgaben.', '2026-12-29 05:45:28.405441+00');
INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body, updated_at) VALUES ('sulu_page_task', 'sulu_page', 'TASK: Statische Sulu-Seite erstellen (teilt sich das Feldschema mit blog_task, aber ohne Shopware-6-HTML-Vorgabe und ohne Blog-Ton).', '# Aufgabe: Statische Sulu-Seite (content_type = blog, cms_type = sulu_page)
Diese Seite ist KEIN Blogartikel und KEIN Verkaufstext, sondern eine sachliche, informative
Inhaltsseite (z. B. Ratgeber-/Themenseite, Über-uns-/Service-Inhalt). Kein Rubrik-/Datumsbezug
wie bei einem Blogartikel — schreibe zeitlos gueltigen Inhalt ohne "News"-Ton.

Halte die Grundregeln oben ein (Duplicate Content, Faktentreue, Flesch ~70) — mit EINER
Ausnahme: fuer HTML-Felder gilt NICHT die SHOPWARE-6-KONFORM-Regel (kein Bootstrap, keine
Font-Awesome-Icons noetig). Diese Seite wird ueber Sulu ausgespielt, nicht ueber Shopware.
Schreibe stattdessen schlichtes, semantisches HTML (<h3>/<h4> fuer Zwischenueberschriften,
<p>, <ul>/<li>, <strong>, <a>) ohne Framework-spezifische CSS-Klassen — das Styling
uebernimmt das jeweilige Sulu-Template.

Erzeuge ausschliesslich die unten definierten Felder, jeweils mit den angegebenen Vorgaben.', '2026-12-29 05:45:28.410779+00');

INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('gsc-daily', 'GSC taeglicher Import', '0 0 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('sitecrawl-weekly', 'Website-Sitecrawl (woechentlich)', '0 0 4 * * 0', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('matomo-visits', 'Matomo Besuche (taeglich)', '0 30 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('matomo-referrers', 'Matomo Referrer (taeglich)', '0 35 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('matomo-landingpages', 'Matomo Landingpages (taeglich)', '0 40 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('matomo-page-metrics', 'Matomo Page-Metrics (taeglich)', '0 45 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('matomo-ai-traffic', 'Matomo KI-Sichtbarkeit (taeglich)', '0 50 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('matomo-goals', 'Matomo Goals/Ecommerce (taeglich)', '0 55 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('matomo-page-performance', 'Matomo Page-Performance (taeglich)', '0 57 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-keywords', 'DataForSEO Keyword-Rankings (woechentlich)', '0 20 6 * * 0', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-visibility-index', 'Eigener Sichtbarkeitsindex (woechentlich)', '0 40 6 * * 0', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-competitors', 'DataForSEO Konkurrenten-Keywords (woechentlich)', '0 0 7 * * 0', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-keyword-gaps', 'Competitor-Keyword-Gap (woechentlich)', '0 10 7 * * 0', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-backlinks', 'DataForSEO Backlink-Profil (monatlich)', '0 0 4 1 * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-lost-backlinks', 'DataForSEO verlorene Backlinks (monatlich)', '0 0 5 1 * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('google-ads-campaigns', 'Google Ads Kampagnen (woechentlich)', '0 0 8 * * 0', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('google-ads-keywords', 'Google Ads Keywords (woechentlich)', '0 20 8 * * 0', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('shopware-daily', 'Shopware-Import (taeglich)', '0 0 5 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('opportunity-daily', 'SEO-Opportunity-Erkennung (taeglich)', '0 0 7 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('impact-daily', 'Impact-Berechnung (taeglich)', '0 15 7 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('trash-cleanup', 'Papierkorb-Bereinigung (30 Tage)', '0 0 3 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-keyword-ideas', 'DataForSEO Keyword-Ideen (monatlich, erster Montag)', '0 0 3 * * 1', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('dataforseo-competitor-discovery', 'DataForSEO Konkurrenten-Erkennung (monatlich, zweiter Montag)', '0 30 3 * * 1', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('gsc-ai-daily', 'GSC KI-Daten taeglicher Import', '0 15 6 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('db-backup', 'Datenbank-Sicherung (täglich)', '0 30 1 * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, last_error, last_duration_seconds, updated_at) VALUES ('disk-check', 'Speicherplatz-Prüfung (stündlich)', '0 15 * * * *', 'unknown', NULL, NULL, NULL, NULL, '2000-01-01 00:00:00+00');

INSERT INTO shared.platform_settings (key, value, updated_at) VALUES ('error_mail_to', '', '2026-12-29 05:45:29.225851+00');

SELECT pg_catalog.setval('demo_cf.field_blocklist_id_seq', 15, true);

SELECT pg_catalog.setval('demo_cf.field_templates_id_seq', 29, true);

-- PostgreSQL database dump complete
