<?php

declare(strict_types=1);

namespace App\Task;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;

/**
 * Statuswechsel, Zurücksetzen und Löschen von Aufgaben. Aufgaben im Papierkorb bleiben unberührt.
 */
final class TaskLifecycle
{
    public function __construct(
        private readonly Connection $connection,
        private readonly N8nTrigger $trigger,
    ) {
    }

    /**
     * Auch der unveränderte Status startet einen Trigger-Status erneut.
     *
     * Prüft den Wechsel gegen die Übergangstabelle, die Reihenfolge erzwingt also nicht nur die Oberfläche.
     * `$viaDraftReview` gilt nur für die Freigabe und Ablehnung eines Entwurfs.
     *
     * @return bool false, wenn die Aufgabe nicht existiert oder im Papierkorb liegt
     *
     * @throws InvalidStatusTransition wenn der Wechsel vom aktuellen Status aus nicht erlaubt ist
     */
    public function changeStatus(string $tenant, int $id, string $status, bool $viaDraftReview = false): bool
    {
        $cf = Schema::cf($tenant);
        $taskType = $this->connection->transactional(function (Connection $connection) use ($cf, $id, $status, $viaDraftReview): string|false {
            $current = $connection->fetchOne("SELECT status FROM {$cf}.cf_tasks WHERE id = ? AND deleted_at IS NULL FOR UPDATE", [$id]);
            if (false === $current) {
                return false;
            }
            if (!TaskStatus::isTransitionAllowed((string) $current, $status, $viaDraftReview)) {
                throw new InvalidStatusTransition((string) $current, $status);
            }
            $taskType = $connection->fetchOne(
                "UPDATE {$cf}.cf_tasks SET status = ?, updated_at = clock_timestamp()
                 WHERE id = ? AND deleted_at IS NULL
                 RETURNING task_type",
                [$status, $id],
            );
            if (false !== $taskType && 'approved' === $status) {
                $this->approveMainDraft($connection, $cf, $id);
            }

            return $taskType;
        });
        if (false === $taskType) {
            return false;
        }

        if (\in_array($status, TaskStatus::TRIGGERS, true)) {
            $this->trigger->queue($tenant, $id, $status, (string) $taskType);
        }

        return true;
    }

    /**
     * Zurück auf offen: Entwürfe werden weich gelöscht, Backups und Optimierungen bleiben als Nachweis.
     */
    public function reset(string $tenant, int $id): bool
    {
        $cf = Schema::cf($tenant);

        return $this->connection->transactional(static function (Connection $connection) use ($cf, $id): bool {
            $changed = $connection->executeStatement(
                "UPDATE {$cf}.cf_tasks
                 SET status = 'open', briefing_data = NULL, seo_research_data = NULL, updated_at = clock_timestamp()
                 WHERE id = ? AND deleted_at IS NULL",
                [$id],
            );
            if (0 === (int) $changed) {
                return false;
            }
            $connection->executeStatement(
                "UPDATE {$cf}.content_drafts SET deleted_at = clock_timestamp() WHERE task_id = ? AND deleted_at IS NULL",
                [$id],
            );

            return true;
        });
    }

    public function setAutoAdvance(string $tenant, int $id, bool $value): bool
    {
        return 0 !== (int) $this->connection->executeStatement(
            \sprintf('UPDATE %s.cf_tasks SET auto_advance = ?, updated_at = clock_timestamp() WHERE id = ? AND deleted_at IS NULL', Schema::cf($tenant)),
            [$value, $id],
            [ParameterType::BOOLEAN, ParameterType::INTEGER],
        );
    }

    /**
     * Manuelles Ziel-Keyword, Agent 2 bevorzugt es vor dem abgeleiteten.
     */
    public function setTargetKeyword(string $tenant, int $id, ?string $keyword): void
    {
        $this->connection->executeStatement(
            \sprintf('UPDATE %s.cf_tasks SET target_keyword = ?, updated_at = clock_timestamp() WHERE id = ? AND deleted_at IS NULL', Schema::cf($tenant)),
            [$keyword, $id],
        );
    }

    /**
     * Merkt den Wechsel nur vor, er läuft nach der Recherche.
     */
    public function setTargetErlebniswelt(string $tenant, int $id, ?string $pageId): void
    {
        $this->connection->executeStatement(
            \sprintf('UPDATE %s.cf_tasks SET target_erlebniswelt = ?, updated_at = clock_timestamp() WHERE id = ? AND deleted_at IS NULL', Schema::cf($tenant)),
            [$pageId, $id],
        );
    }

    public function moveToTrash(string $tenant, int $id): void
    {
        $cf = Schema::cf($tenant);
        $this->connection->transactional(function (Connection $connection) use ($cf, $id): void {
            $this->reopenOpportunities($connection, $cf, $id);
            $connection->executeStatement("UPDATE {$cf}.cf_tasks SET deleted_at = clock_timestamp() WHERE id = ? AND deleted_at IS NULL", [$id]);
        });
    }

    public function restore(string $tenant, int $id): void
    {
        $this->connection->executeStatement(
            \sprintf('UPDATE %s.cf_tasks SET deleted_at = NULL WHERE id = ? AND deleted_at IS NOT NULL', Schema::cf($tenant)),
            [$id],
        );
    }

    /**
     * Endgültiges Löschen, nur aus dem Papierkorb. agent_errors hat bewusst keinen Fremdschlüssel.
     */
    public function deleteFromTrash(string $tenant, int $id): void
    {
        $cf = Schema::cf($tenant);
        $this->connection->transactional(function (Connection $connection) use ($cf, $id): void {
            $trashed = $connection->fetchOne("SELECT 1 FROM {$cf}.cf_tasks WHERE id = ? AND deleted_at IS NOT NULL", [$id]);
            if (false === $trashed) {
                return;
            }
            $this->reopenOpportunities($connection, $cf, $id);
            $connection->executeStatement("DELETE FROM {$cf}.agent_errors WHERE task_id = ?", [$id]);
            $connection->executeStatement("DELETE FROM {$cf}.cf_tasks WHERE id = ?", [$id]);
        });
    }

    /**
     * Agent 5 sucht einen freigegebenen Entwurf, deshalb zieht jeder Weg nach „approved“ ihn mit.
     */
    private function approveMainDraft(Connection $connection, string $cf, int $id): void
    {
        $connection->executeStatement(
            "UPDATE {$cf}.content_drafts
             SET status = 'approved', rejection_reason = NULL
             WHERE id = (
                 SELECT id FROM {$cf}.content_drafts
                 WHERE task_id = ? AND deleted_at IS NULL AND (platform IS NULL OR platform = '')
                 ORDER BY id DESC LIMIT 1
             ) AND status != 'approved'",
            [$id],
        );
    }

    /**
     * Die Erkennung fasst angenommene Opportunities nie wieder an. Ohne Rücksetzen blieben sie für immer verwaist.
     */
    private function reopenOpportunities(Connection $connection, string $cf, int $id): void
    {
        $connection->executeStatement(
            "UPDATE {$cf}.cf_seo_opportunities
             SET status = 'new', task_id = NULL, updated_at = clock_timestamp()
             WHERE task_id = ? AND status = 'accepted'
               AND EXISTS (SELECT 1 FROM {$cf}.cf_tasks WHERE id = ? AND status != 'published')",
            [$id, $id],
        );
    }
}
