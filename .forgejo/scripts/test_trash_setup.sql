-- Test of core/cron/trash-cleanup-delete.sql: setup, the cron script and test_trash_assert.sql run in one
-- transaction that is rolled back. Tenant trash_a is the renamed template (with all foreign keys),
-- trash_b is a second tenant to prove that the script loops over every tenant.
BEGIN;

ALTER SCHEMA tenant_template RENAME TO trash_a;
ALTER SCHEMA tenant_template_cf RENAME TO trash_a_cf;
INSERT INTO shared.tenants (slug, display_name) VALUES ('trash_a', 'a'), ('trash_b', 'b');

CREATE SCHEMA trash_b;
CREATE SCHEMA trash_b_cf;
CREATE TABLE trash_b_cf.cf_tasks (LIKE trash_a_cf.cf_tasks INCLUDING ALL);
CREATE TABLE trash_b_cf.cf_seo_opportunities (LIKE trash_a_cf.cf_seo_opportunities INCLUDING ALL);
CREATE TABLE trash_b_cf.agent_errors (LIKE trash_a_cf.agent_errors INCLUDING ALL);
CREATE TABLE trash_b_cf.content_drafts (LIKE trash_a_cf.content_drafts INCLUDING ALL);
CREATE TABLE trash_b_cf.content_backups (LIKE trash_a_cf.content_backups INCLUDING ALL);
CREATE TABLE trash_b_cf.content_optimizations (LIKE trash_a_cf.content_optimizations INCLUDING ALL);

-- Task 900001 is alive, task 900002 has been in the trash for 40 days.
INSERT INTO trash_a_cf.cf_tasks (id, task_type, cms_type, locale, url, status, deleted_at) OVERRIDING SYSTEM VALUE VALUES
    (900001, 'product', 'shopware_product', 'de-DE', 'https://test.invalid/live', 'published', NULL),
    (900002, 'product', 'shopware_product', 'de-DE', 'https://test.invalid/trash', 'published', now() - interval '40 days');
INSERT INTO trash_b_cf.cf_tasks (id, task_type, cms_type, locale, url, status, deleted_at) OVERRIDING SYSTEM VALUE VALUES
    (900003, 'product', 'shopware_product', 'de-DE', 'https://test.invalid/b', 'published', now() - interval '40 days');

-- Old deleted drafts of the live task: one with a backup (stays), one without (goes).
INSERT INTO trash_a_cf.content_drafts (id, task_id, locale, deleted_at) OVERRIDING SYSTEM VALUE VALUES
    (900001, 900001, 'de-DE', now() - interval '40 days'),
    (900002, 900001, 'de-DE', now() - interval '40 days'),
    (900003, 900002, 'de-DE', NULL);
INSERT INTO trash_a_cf.content_backups (task_id, draft_id, url, locale, cms_type, backup_data) VALUES
    (900001, 900001, 'https://test.invalid/live', 'de-DE', 'shopware_product', '{}'),
    (900002, 900003, 'https://test.invalid/trash', 'de-DE', 'shopware_product', '{}');
