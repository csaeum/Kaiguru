<?php

declare(strict_types=1);

namespace App\Gsc;

use App\Tenant\Market;
use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Search-Console-Zahlen zu einer Seite und die bisherigen Optimierungen dieser Seite.
 */
final class GscRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function topKeywords(string $tenant, string $url, string $locale, int $days = 90): array
    {
        $channel = Market::CHANNELS[$locale] ?? null;
        if (null === $channel) {
            return [];
        }

        return $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT query,
                        round(avg(avg_position)::numeric, 1) AS avg_pos,
                        sum(impressions) AS impressions,
                        sum(clicks) AS clicks,
                        CASE WHEN sum(impressions) > 0 THEN round(sum(clicks)::numeric / sum(impressions), 4) ELSE 0 END AS ctr
                 FROM %s.gsc_page_queries
                 WHERE url = ? AND sales_channel = ? AND date >= current_date - make_interval(days => ?)
                 GROUP BY query
                 ORDER BY impressions DESC
                 LIMIT 30',
                Schema::dwh($tenant),
            ),
            [$url, $channel, $days],
        );
    }

    /**
     * Verlauf über alle Märkte: Position vor der Optimierung und heute.
     *
     * @return list<array<string, mixed>>
     */
    public function optimizations(string $tenant, string $url, int $daysCurrent = 30): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT o.id, o.task_id, o.locale, o.optimized_at, array_to_string(o.fields_changed, ', ') AS fields_changed,
                        o.position_before, g.position_now
                 FROM %s.content_optimizations o
                 LEFT JOIN LATERAL (
                     SELECT round(avg(avg_position)::numeric, 1) AS position_now
                     FROM %s.gsc_page_queries
                     WHERE url = o.url
                       AND sales_channel = CASE o.locale
                             WHEN 'de-DE' THEN 'de' WHEN 'de-AT' THEN 'at' WHEN 'de-CH' THEN 'ch' WHEN 'en-INT' THEN 'international' WHEN 'fr-FR' THEN 'fr'
                           END
                       AND date >= current_date - make_interval(days => ?)
                 ) g ON true
                 WHERE o.url = ?
                 ORDER BY o.optimized_at DESC",
                Schema::cf($tenant),
                Schema::dwh($tenant),
            ),
            [$daysCurrent, $url],
        );
    }
}
