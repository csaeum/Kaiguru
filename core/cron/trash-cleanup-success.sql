-- core/cron/trash-cleanup-success.sql
UPDATE shared.cf_cron_status
SET status = 'success', finished_at = clock_timestamp(), last_error = NULL, updated_at = clock_timestamp()
WHERE job_name = 'trash-cleanup';
