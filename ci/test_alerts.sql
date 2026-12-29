-- Test of shared.due_alerts() and shared.mark_alerts_sent() (Issue #532). Runs in the CI job
-- migrations-fresh-bootstrap after the tenant template was built, and rolls everything back.
BEGIN;

DELETE FROM shared.cf_cron_status;
DELETE FROM shared.alert_state;

INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, last_error, updated_at) VALUES
    ('job-error',   'x', '0 0 3 * * *', 'error',   E'boom\nsecond line', now()),
    ('job-ok',      'x', '0 0 3 * * *', 'success', NULL, now()),
    ('job-overdue', 'x', '0 0 3 * * *', 'success', NULL, now() - interval '3 days'),
    ('job-weekly',  'x', '0 0 3 * * 0', 'success', NULL, now() - interval '10 days');

DO $$
DECLARE slug text;
BEGIN
    FOREACH slug IN ARRAY ARRAY['alert_a', 'alert_b'] LOOP
        INSERT INTO shared.tenants (slug, display_name) VALUES (slug, slug);
        EXECUTE format('CREATE SCHEMA %I', slug);
        EXECUTE format('CREATE SCHEMA %I', slug || '_cf');
        EXECUTE format('CREATE TABLE %I.agent_errors (LIKE tenant_template_cf.agent_errors INCLUDING ALL)', slug || '_cf');
        EXECUTE format('CREATE TABLE %I.own_visibility_index (LIKE tenant_template.own_visibility_index INCLUDING ALL)', slug);
    END LOOP;
END
$$;

INSERT INTO alert_a_cf.agent_errors (id, task_id, agent, error_message) VALUES (1, 12, 'agent3', 'first');
INSERT INTO alert_b_cf.agent_errors (id, task_id, agent, error_message) VALUES (1, 7, 'agent5', 'second');
INSERT INTO alert_b_cf.agent_errors (id, task_id, agent, error_message, created_at)
    VALUES (2, 8, 'agent5', 'too old', now() - interval '2 days');
INSERT INTO tenant_template_cf.agent_errors (id, task_id, agent, error_message) VALUES (900001, 1, 'agent1', 'template');

-- alert_a drops by half, alert_b only by a tenth.
INSERT INTO alert_a.own_visibility_index
    (sales_channel, date, visibility_score_current)
VALUES ('de', current_date - 7, 100), ('de', current_date, 50);
INSERT INTO alert_b.own_visibility_index
    (sales_channel, date, visibility_score_current)
VALUES ('de', current_date - 7, 100), ('de', current_date, 90);

SET LOCAL ROLE n8n_app;

DO $$
DECLARE
    found text;
    keys jsonb;
BEGIN
    SELECT string_agg(split_part(alert_key, ':', 1) || ':' || split_part(alert_key, ':', 2), ',' ORDER BY alert_key),
           jsonb_agg(alert_key)
      INTO found, keys FROM shared.due_alerts();
    ASSERT found = 'agent:alert_a,agent:alert_b,cron-error:job-error,cron-overdue:job-overdue,visibility:alert_a',
        format('unexpected alerts: %s', found);
    ASSERT EXISTS (SELECT 1 FROM shared.due_alerts() WHERE message = 'alert_a: agent3 (Task 12): first'),
        'agent message has to name tenant, agent and task';
    ASSERT EXISTS (SELECT 1 FROM shared.due_alerts() WHERE message = 'Cronjob job-error (error): boom second line'),
        'cron message has to be one line';

    PERFORM shared.mark_alerts_sent(keys);
    ASSERT NOT EXISTS (SELECT 1 FROM shared.due_alerts()), 'sent alerts must not repeat right away';
END
$$;

RESET ROLE;
UPDATE shared.alert_state SET last_sent_at = now() - interval '5 hours';
SET LOCAL ROLE n8n_app;

DO $$
DECLARE found text;
BEGIN
    SELECT string_agg(split_part(alert_key, ':', 1), ',' ORDER BY alert_key) INTO found FROM shared.due_alerts();
    ASSERT found = 'cron-error,cron-overdue', format('after 5 hours only cron alerts repeat, got: %s', found);
END
$$;

RESET ROLE;
UPDATE shared.alert_state SET last_sent_at = now() - interval '25 hours';
SET LOCAL ROLE n8n_app;

DO $$
DECLARE found text;
BEGIN
    SELECT string_agg(split_part(alert_key, ':', 1), ',' ORDER BY alert_key) INTO found FROM shared.due_alerts();
    ASSERT found = 'cron-error,cron-overdue,visibility', format('agent errors are sent once, got: %s', found);
END
$$;

ROLLBACK;
