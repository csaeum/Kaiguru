-- core/cron/trash-cleanup-error.sql
UPDATE shared.cf_cron_status
SET status = 'error', finished_at = clock_timestamp(),
    last_error = 'DELETE fehlgeschlagen -- Details in den Ofelia-Logs (docker logs v2-ofelia)',
    updated_at = clock_timestamp()
WHERE job_name = 'trash-cleanup';
