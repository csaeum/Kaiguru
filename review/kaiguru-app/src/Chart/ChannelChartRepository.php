<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Kanal-Korrelation: Zeitreihen eines Marktes (GSC-Klicks, Matomo-Besuche, Sichtbarkeitsindex)
 * und die Tabelle je URL mit letzter Optimierung und Wirkung.
 */
final class ChannelChartRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return array{clicks: array<string, float>, visits: array<string, float>, visibility: array<string, float>}
     */
    public function series(string $tenant, string $channel, Period $period): array
    {
        $dwh = Schema::dwh($tenant);

        return [
            'clicks' => $this->pairs(
                \sprintf('SELECT date::text AS d, sum(clicks) AS v FROM %s.gsc_page_metrics WHERE sales_channel = ? AND date BETWEEN ? AND ? GROUP BY date ORDER BY date', $dwh),
                $channel,
                $period,
            ),
            'visits' => $this->pairs(
                \sprintf('SELECT date::text AS d, nb_visits AS v FROM %s.matomo_visits WHERE sales_channel = ? AND date BETWEEN ? AND ? ORDER BY date', $dwh),
                $channel,
                $period,
            ),
            'visibility' => $this->pairs(
                \sprintf('SELECT date::text AS d, visibility_score_current AS v FROM %s.own_visibility_index WHERE sales_channel = ? AND visibility_score_current IS NOT NULL AND date BETWEEN ? AND ? ORDER BY date', $dwh),
                $channel,
                $period,
            ),
        ];
    }

    /**
     * Je URL der letzten 30 Tage: GSC-Klicks/Position, Matomo-Besuche, letzte Optimierung, Positionsgewinn.
     * `position_improvement` ist NULL, solange keine Optimierung mit vollem 30-Tage-Fenster vorliegt.
     *
     * @return list<array{url: string, clicks: ?int, position: ?float, visits: ?int, optimized_at: ?string, improvement: ?float}>
     */
    public function urlTable(string $tenant, string $channel, string $search, int $limit = 100): array
    {
        $dwh = Schema::dwh($tenant);
        $cf = Schema::cf($tenant);
        $like = '%'.addcslashes($search, '\\%_').'%';

        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT g.url, g.clicks, g.position, m.visits, co.optimized_at::text AS optimized_at, oi.position_improvement AS improvement
                 FROM (
                     SELECT url, sum(clicks) AS clicks, avg(avg_position) AS position
                     FROM %1$s.gsc_page_metrics
                     WHERE sales_channel = :channel AND date >= current_date - 30 AND url ILIKE :like
                     GROUP BY url
                 ) g
                 LEFT JOIN (
                     SELECT url, sum(visits) AS visits
                     FROM %1$s.matomo_page_metrics
                     WHERE sales_channel = :channel AND date >= current_date - 30
                     GROUP BY url
                 ) m ON m.url = g.url
                 LEFT JOIN LATERAL (
                     SELECT optimized_at FROM %2$s.content_optimizations c WHERE c.url = g.url ORDER BY optimized_at DESC LIMIT 1
                 ) co ON true
                 LEFT JOIN LATERAL (
                     SELECT position_improvement FROM %2$s.optimization_impact i
                     WHERE i.url = g.url AND i.window_days = 30 ORDER BY optimized_at DESC LIMIT 1
                 ) oi ON true
                 ORDER BY g.clicks DESC NULLS LAST
                 LIMIT %3$d',
                $dwh,
                $cf,
                $limit,
            ),
            ['channel' => $channel, 'like' => $like],
        );

        return array_map(static fn (array $r): array => [
            'url' => (string) $r['url'],
            'clicks' => null === $r['clicks'] ? null : (int) $r['clicks'],
            'position' => null === $r['position'] ? null : (float) $r['position'],
            'visits' => null === $r['visits'] ? null : (int) $r['visits'],
            'optimized_at' => $r['optimized_at'],
            'improvement' => null === $r['improvement'] ? null : (float) $r['improvement'],
        ], $rows);
    }

    /**
     * @return array<string, float>
     */
    private function pairs(string $sql, string $channel, Period $period): array
    {
        $out = [];
        foreach ($this->connection->fetchAllAssociative($sql, [$channel, ...$period->bounds()]) as $row) {
            $out[(string) $row['d']] = (float) $row['v'];
        }

        return $out;
    }
}
