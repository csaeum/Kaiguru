<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Seite „Wirkung“: was die veröffentlichten Optimierungen gebracht haben.
 */
final class ImpactRepository
{
    /** Vergleichsfenster in Tagen, wie sie die Sicht optimization_impact kennt. */
    public const WINDOWS = [30, 60, 90];

    // The view delivers the CTR change as a ratio (0..1), the page shows percentage points.
    private const COLUMNS = 'url, locale, optimized_at::date::text AS optimized_on, position_before, position_after, position_improvement, round(ctr_delta_pct_points * 100, 2) AS ctr_delta_pct_points, impressions_delta_pct, after_window_complete';

    public function __construct(private readonly Connection $connection)
    {
    }

    /** Mittlere Tage von der Anlage bis zur Veröffentlichung, null ohne veröffentlichte Aufgabe. */
    public function averageDays(string $tenant): ?float
    {
        $value = $this->connection->fetchOne(\sprintf(
            "SELECT round(avg(extract(epoch FROM (published_at - created_at)) / 86400)::numeric, 1)
             FROM %s.cf_tasks WHERE status = 'published' AND published_at IS NOT NULL AND deleted_at IS NULL",
            Schema::cf($tenant),
        ));

        return is_numeric($value) ? (float) $value : null;
    }

    /** @return list<array<string, mixed>> */
    public function best(string $tenant, int $window): array
    {
        return $this->impact($tenant, $window, 'AND after_window_complete AND position_improvement > 0', 'position_improvement DESC', 10);
    }

    /** @return list<array<string, mixed>> */
    public function ineffective(string $tenant, int $window): array
    {
        return $this->impact($tenant, $window, 'AND after_window_complete AND position_improvement <= 0', 'optimized_at DESC', 100);
    }

    /** @return list<array<string, mixed>> */
    public function latest(string $tenant, int $window): array
    {
        return $this->impact($tenant, $window, '', 'optimized_at DESC', 100);
    }

    /**
     * Aktive Shopseiten, die nie oder seit mehr als sechs Monaten nicht optimiert wurden.
     *
     * @return list<array<string, mixed>>
     */
    public function stalePages(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(\sprintf(
            "SELECT p.url, p.name, max(o.optimized_at)::date::text AS optimized_on
             FROM %s.shopware_pages p
             LEFT JOIN %s.content_optimizations o ON o.url = p.url
             WHERE p.active = true
             GROUP BY p.url, p.name
             HAVING max(o.optimized_at) IS NULL OR max(o.optimized_at) < now() - interval '6 months'
             ORDER BY max(o.optimized_at) ASC NULLS FIRST, p.url
             LIMIT 5",
            Schema::dwh($tenant),
            Schema::cf($tenant),
        ));
    }

    /**
     * @param string $filter fester SQL-Teil aus dieser Klasse
     *
     * @return list<array<string, mixed>>
     */
    private function impact(string $tenant, int $window, string $filter, string $order, int $limit): array
    {
        return $this->connection->fetchAllAssociative(\sprintf(
            'SELECT %s FROM %s.optimization_impact WHERE window_days = ? %s ORDER BY %s LIMIT %d',
            self::COLUMNS,
            Schema::cf($tenant),
            $filter,
            $order,
            $limit,
        ), [$window]);
    }
}
