<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Seite Pipeline-Gesundheit: letzter Lauf je Cronjob und Agent-Fehler im Zeitraum.
 */
final class PipelineHealthRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Letzter Lauf je Cronjob. shared.cf_cron_status hält nur den aktuellen Stand, keinen Verlauf.
     * Fehlerhafte und hängende Jobs stehen oben.
     *
     * @return list<array{job: string, label: string, status: string, started: ?string, finished: ?string, duration: ?float, schedule: string, error: ?string}>
     */
    public function jobs(): array
    {
        $rows = $this->connection->fetchAllAssociative(
            "SELECT job_name, label, status, started_at::text AS started, finished_at::text AS finished,
                    last_duration_seconds AS duration, schedule, last_error AS error
             FROM shared.cf_cron_status
             ORDER BY CASE status WHEN 'error' THEN 0 WHEN 'unknown' THEN 1 WHEN 'running' THEN 2 ELSE 3 END,
                      finished_at DESC NULLS LAST, label",
        );

        return array_map(static fn (array $r): array => [
            'job' => (string) $r['job_name'],
            'label' => (string) $r['label'],
            'status' => (string) $r['status'],
            'started' => null === $r['started'] ? null : (string) $r['started'],
            'finished' => null === $r['finished'] ? null : (string) $r['finished'],
            'duration' => null === $r['duration'] ? null : (float) $r['duration'],
            'schedule' => (string) $r['schedule'],
            'error' => null === $r['error'] ? null : (string) $r['error'],
        ], $rows);
    }

    /**
     * Fehleranzahl je Agent im Zeitraum.
     *
     * @return list<array{agent: string, errors: int}>
     */
    public function errorsByAgent(string $tenant, int $days): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT agent, count(*) AS errors FROM %s.agent_errors
                 WHERE created_at >= now() - make_interval(days => ?)
                 GROUP BY agent ORDER BY count(*) DESC, agent',
                Schema::cf($tenant),
            ),
            [$days],
        );

        return array_map(static fn (array $r): array => ['agent' => (string) $r['agent'], 'errors' => (int) $r['errors']], $rows);
    }

    /**
     * Die letzten Agent-Fehler im Zeitraum.
     *
     * @return list<array{at: string, agent: string, task: ?int, message: string}>
     */
    public function recentErrors(string $tenant, int $days, int $limit = 50): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT created_at::text AS at, agent, task_id, left(error_message, 200) AS message FROM %s.agent_errors
                 WHERE created_at >= now() - make_interval(days => ?)
                 ORDER BY created_at DESC LIMIT %d',
                Schema::cf($tenant),
                $limit,
            ),
            [$days],
        );

        return array_map(static fn (array $r): array => [
            'at' => (string) $r['at'],
            'agent' => (string) $r['agent'],
            'task' => null === $r['task_id'] ? null : (int) $r['task_id'],
            'message' => (string) $r['message'],
        ], $rows);
    }
}
