<?php

declare(strict_types=1);

namespace App\Task;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Lesen von Aufgaben.
 */
final class TaskRepository
{
    private const PUBLISHED_LIMIT = 200;

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function forBoard(string $tenant, ?string $locale, ?string $cmsType, ?string $priority): array
    {
        [$where, $params] = $this->filter($locale, $cmsType, $priority);

        return $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT id, title, locale, cms_type, status, priority, create_social_posts, url
                 FROM %s.cf_tasks
                 WHERE deleted_at IS NULL AND status != 'published' %s
                 ORDER BY CASE priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 4 END,
                          updated_at DESC NULLS LAST, id DESC",
                Schema::cf($tenant),
                $where,
            ),
            $params,
        );
    }

    /**
     * Zuletzt veröffentlichte Aufgaben, die Obergrenze bremst das Wachstum der Seite.
     *
     * @return list<array<string, mixed>>
     */
    public function published(string $tenant, ?string $locale, ?string $cmsType): array
    {
        [$where, $params] = $this->filter($locale, $cmsType, null);

        return $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT id, title, locale, cms_type, url, updated_at
                 FROM %s.cf_tasks
                 WHERE deleted_at IS NULL AND status = 'published' %s
                 ORDER BY updated_at DESC NULLS LAST, id DESC
                 LIMIT %d",
                Schema::cf($tenant),
                $where,
                self::PUBLISHED_LIMIT,
            ),
            $params,
        );
    }

    /**
     * @return array<string, mixed>|null
     */
    public function find(string $tenant, int $id): ?array
    {
        $task = $this->connection->fetchAssociative(
            \sprintf('SELECT * FROM %s.cf_tasks WHERE id = ?', Schema::cf($tenant)),
            [$id],
        );

        return false === $task ? null : $task;
    }

    /**
     * Opportunities, aus denen die Aufgabe entstanden ist.
     *
     * @return list<array<string, mixed>>
     */
    public function opportunities(string $tenant, int $id): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT id, opportunity_type, keyword, avg_position, impressions, ctr, optimization_goal
                 FROM %s.cf_seo_opportunities
                 WHERE task_id = ?
                 ORDER BY opportunity_type, id',
                Schema::cf($tenant),
            ),
            [$id],
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function backups(string $tenant, int $id): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT id, backup_reason, created_at, restored_at FROM %s.content_backups WHERE task_id = ? ORDER BY created_at DESC, id DESC', Schema::cf($tenant)),
            [$id],
        );
    }

    /**
     * Noch nicht zurückgeschriebenes Backup genau dieser Aufgabe, nicht im Papierkorb.
     */
    public function hasOpenBackup(string $tenant, int $id, int $backupId): bool
    {
        return false !== $this->connection->fetchOne(
            \sprintf(
                'SELECT 1 FROM %1$s.content_backups b JOIN %1$s.cf_tasks t ON t.id = b.task_id
                 WHERE b.id = ? AND b.task_id = ? AND b.restored_at IS NULL AND t.deleted_at IS NULL',
                Schema::cf($tenant),
            ),
            [$backupId, $id],
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function statusHistory(string $tenant, int $id): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT old_status, new_status, changed_at FROM %s.cf_task_status_history WHERE task_id = ? ORDER BY changed_at DESC, id DESC', Schema::cf($tenant)),
            [$id],
        );
    }

    /**
     * Neuester Lauf je Agent, nach Agent geschlüsselt.
     *
     * @return array<string, array<string, mixed>>
     */
    public function latestRuns(string $tenant, int $id): array
    {
        $runs = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT DISTINCT ON (agent) agent, status, started_at, duration_seconds, error_message,
                        EXTRACT(EPOCH FROM clock_timestamp() - started_at) AS elapsed_seconds
                 FROM %s.cf_agent_runs
                 WHERE task_id = ?
                 ORDER BY agent, started_at DESC',
                Schema::cf($tenant),
            ),
            [$id],
        );

        return array_column($runs, null, 'agent');
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function errors(string $tenant, int $id): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT agent, error_message, created_at FROM %s.agent_errors WHERE task_id = ? ORDER BY created_at DESC', Schema::cf($tenant)),
            [$id],
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function trash(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT id, title, locale, cms_type, status, deleted_at, (deleted_at + INTERVAL '30 days')::date AS purge_at
                 FROM %s.cf_tasks
                 WHERE deleted_at IS NOT NULL
                 ORDER BY deleted_at DESC",
                Schema::cf($tenant),
            ),
        );
    }

    /**
     * @return array{string, array<string, string>}
     */
    private function filter(?string $locale, ?string $cmsType, ?string $priority): array
    {
        $values = array_filter(['locale' => $locale, 'cms_type' => $cmsType, 'priority' => $priority], static fn (?string $value): bool => null !== $value);
        $where = implode('', array_map(static fn (string $column): string => \sprintf(' AND %1$s = :%1$s', $column), array_keys($values)));

        return [$where, $values];
    }
}
