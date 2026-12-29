-- core/cron/trash-cleanup-delete.sql
-- Der eigentliche Cleanup ueber alle Mandanten. Laeuft mit -v ON_ERROR_STOP=1, damit ein Fehler hier
-- den Exit-Code ungleich 0 liefert und trash-cleanup-error.sql statt -success.sql greift.
-- Der DO-Block ist eine Transaktion: bei einem Fehler bleibt alles unveraendert.
--
-- Aufgaben im Papierkorb werden nach 30 Tagen samt Entwuerfen und Backups geloescht (CASCADE).
-- Geloeschte Entwuerfe einer Aufgabe, die NICHT im Papierkorb liegt, bleiben, solange ein Backup,
-- eine Optimierung oder ein abgeleiteter Entwurf auf sie zeigt: Der Rueckweg darf nicht verloren gehen.

DO $do$
DECLARE
    t record;
BEGIN
    FOR t IN SELECT cf_schema FROM shared.migration_targets() WHERE dwh_schema <> 'tenant_template' LOOP
        -- Issue #120: eine geloeschte, nicht veroeffentlichte Aufgabe darf ihre Opportunity nicht fuer
        -- immer im Status 'accepted' zuruecklassen. Muss vor dem DELETE der Aufgaben laufen.
        EXECUTE format($q$
            UPDATE %1$I.cf_seo_opportunities o
            SET status = 'new', task_id = NULL, updated_at = clock_timestamp()
            FROM %1$I.cf_tasks t
            WHERE o.task_id = t.id AND o.status = 'accepted' AND t.status != 'published'
              AND t.deleted_at < now() - INTERVAL '30 days'
        $q$, t.cf_schema);

        -- agent_errors.task_id hat bewusst keine FK-Constraint, deshalb hier ausdruecklich.
        EXECUTE format($q$
            DELETE FROM %1$I.agent_errors a
            USING %1$I.cf_tasks t
            WHERE a.task_id = t.id AND t.deleted_at < now() - INTERVAL '30 days'
        $q$, t.cf_schema);

        EXECUTE format($q$DELETE FROM %1$I.cf_tasks WHERE deleted_at < now() - INTERVAL '30 days'$q$, t.cf_schema);

        EXECUTE format($q$
            DELETE FROM %1$I.content_drafts d
            WHERE d.deleted_at < now() - INTERVAL '30 days'
              AND NOT EXISTS (SELECT 1 FROM %1$I.content_backups b WHERE b.draft_id = d.id)
              AND NOT EXISTS (SELECT 1 FROM %1$I.content_optimizations o WHERE o.draft_id = d.id)
              AND NOT EXISTS (SELECT 1 FROM %1$I.content_drafts c WHERE c.parent_draft_id = d.id)
        $q$, t.cf_schema);
    END LOOP;
END
$do$;
