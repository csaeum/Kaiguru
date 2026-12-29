-- core/cron/trash-cleanup-start.sql
-- Wird von Ofelia vor dem eigentlichen Cleanup ausgefuehrt (siehe core/docker-compose.yml).
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, updated_at)
VALUES ('trash-cleanup', 'Papierkorb-Bereinigung (30 Tage)', '0 0 3 * * *', 'running', clock_timestamp(), NULL, clock_timestamp())
ON CONFLICT (job_name) DO UPDATE SET
    status = 'running', started_at = clock_timestamp(), finished_at = NULL,
    last_error = NULL, updated_at = clock_timestamp();
