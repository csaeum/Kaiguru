-- Checks after core/cron/trash-cleanup-delete.sql, see test_trash_setup.sql.
DO $$
BEGIN
    ASSERT (SELECT array_agg(id ORDER BY id) FROM trash_a_cf.cf_tasks) = ARRAY[900001]::bigint[], 'old trashed task must be gone';
    ASSERT (SELECT array_agg(id ORDER BY id) FROM trash_a_cf.content_drafts) = ARRAY[900001]::bigint[],
        'only the draft with a backup stays';
    ASSERT (SELECT array_agg(task_id ORDER BY task_id) FROM trash_a_cf.content_backups) = ARRAY[900001]::bigint[],
        'backups of the live task stay, those of the trashed task are gone';
    ASSERT NOT EXISTS (SELECT 1 FROM trash_b_cf.cf_tasks), 'the second tenant must be cleaned too';
END
$$;

ROLLBACK;
