<?php

declare(strict_types=1);

namespace App\Draft;

use App\Task\TaskLifecycle;
use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Freigeben und Ablehnen. Nur ein noch offener Entwurf kommt durch, so startet ein doppelter Klick
 * Agent 5 nicht zweimal. Beim Haupt-Entwurf zählt nur der neueste, und die Aufgabe zieht mit.
 */
final class DraftReview
{
    public function __construct(
        private readonly Connection $connection,
        private readonly TaskLifecycle $lifecycle,
    ) {
    }

    /**
     * @return bool false, wenn der Entwurf nicht mehr offen ist
     */
    public function approve(string $tenant, int $taskId, int $draftId): bool
    {
        return $this->decide($tenant, $taskId, $draftId, 'approved', null, 'approved');
    }

    /**
     * Die Aufgabe geht zurück auf Erstellen, Agent 3 schreibt neu.
     */
    public function reject(string $tenant, int $taskId, int $draftId, string $reason): bool
    {
        return $this->decide($tenant, $taskId, $draftId, 'rejected', $reason, 'creating');
    }

    private function decide(string $tenant, int $taskId, int $draftId, string $status, ?string $reason, string $taskStatus): bool
    {
        $cf = Schema::cf($tenant);

        return $this->connection->transactional(function (Connection $connection) use ($tenant, $cf, $taskId, $draftId, $status, $reason, $taskStatus): bool {
            $platform = $connection->fetchOne(
                "UPDATE {$cf}.content_drafts d SET status = ?, rejection_reason = ?
                 WHERE d.id = ? AND d.task_id = ? AND d.deleted_at IS NULL
                   AND (d.status IN ('draft', 'in_qa', 'qa_failed') OR (d.status = 'approved' AND EXISTS (
                       SELECT 1 FROM {$cf}.cf_tasks r WHERE r.id = d.task_id AND r.status = 'review'
                   )))
                   AND EXISTS (SELECT 1 FROM {$cf}.cf_tasks t WHERE t.id = d.task_id AND t.deleted_at IS NULL)
                   AND (COALESCE(d.platform, '') != '' OR d.id = (
                       SELECT max(n.id) FROM {$cf}.content_drafts n
                       WHERE n.task_id = d.task_id AND COALESCE(n.platform, '') = '' AND n.deleted_at IS NULL
                   ))
                 RETURNING COALESCE(d.platform, '')",
                [$status, $reason, $draftId, $taskId],
            );
            if (false === $platform) {
                return false;
            }

            return '' !== $platform || $this->lifecycle->changeStatus($tenant, $taskId, $taskStatus, true);
        });
    }
}
