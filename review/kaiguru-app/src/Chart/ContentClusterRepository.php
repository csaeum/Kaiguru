<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Content-Cluster-Seite: Suchanfragen, für die mehrere URLs ranken, mit Seitentyp und
 * Klicktiefe aus dem Screaming-Frog-Crawl (Tabelle site_pages).
 */
final class ContentClusterRepository
{
    public const NOT_CRAWLED = 'nicht im Crawl';

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Die Suchanfragen mit den meisten Impressionen, für die mindestens zwei URLs ranken.
     *
     * @return list<array{
     *     query: string,
     *     impressions: int,
     *     types: array<string, int>,
     *     hint: string,
     *     urls: list<array{url: string, impressions: int, clicks: int, position: float, page_type: string, crawl_depth: ?int}>
     * }>
     */
    public function clusters(string $tenant, string $channel, Period $period, int $limit = 50): array
    {
        $schema = Schema::dwh($tenant);
        [$from, $to] = $period->bounds();
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'WITH k AS (
                     SELECT query, sum(impressions) AS imp
                     FROM %1$s.gsc_page_queries
                     WHERE sales_channel = ? AND date BETWEEN ? AND ?
                     GROUP BY query
                     HAVING count(DISTINCT url) >= 2
                     ORDER BY sum(impressions) DESC
                     LIMIT %2$d
                 )
                 SELECT g.query, g.url, sum(g.impressions) AS impressions, sum(g.clicks) AS clicks,
                        avg(g.avg_position) AS position, p.page_type, p.crawl_depth, k.imp
                 FROM %1$s.gsc_page_queries g
                 JOIN k ON k.query = g.query
                 LEFT JOIN %1$s.site_pages p ON p.sales_channel = g.sales_channel AND p.url = g.url
                 WHERE g.sales_channel = ? AND g.date BETWEEN ? AND ?
                 GROUP BY g.query, g.url, p.page_type, p.crawl_depth, k.imp
                 ORDER BY k.imp DESC, g.query, sum(g.impressions) DESC',
                $schema,
                $limit,
            ),
            [$channel, $from, $to, $channel, $from, $to],
        );

        $clusters = [];
        foreach ($rows as $r) {
            $query = (string) $r['query'];
            $type = null === $r['page_type'] || '' === $r['page_type'] ? self::NOT_CRAWLED : (string) $r['page_type'];
            $clusters[$query] ??= ['query' => $query, 'impressions' => (int) $r['imp'], 'types' => [], 'hint' => '', 'urls' => []];
            $clusters[$query]['types'][$type] = ($clusters[$query]['types'][$type] ?? 0) + 1;
            $clusters[$query]['urls'][] = [
                'url' => (string) $r['url'],
                'impressions' => (int) $r['impressions'],
                'clicks' => (int) $r['clicks'],
                'position' => (float) $r['position'],
                'page_type' => $type,
                'crawl_depth' => null === $r['crawl_depth'] ? null : (int) $r['crawl_depth'],
            ];
        }

        foreach ($clusters as &$c) {
            $c['hint'] = self::hint($c['types']);
        }
        unset($c);

        return array_values($clusters);
    }

    /**
     * Kurzer Hinweis zur Seitentyp-Verteilung, gleiche Regel wie die Empfehlung des Opportunity-Detektors.
     *
     * @param array<string, int> $types
     */
    public static function hint(array $types): string
    {
        if (($types['Kategorie'] ?? 0) > 0) {
            return 'Kategorieseite stärken, die anderen Typen darauf verlinken.';
        }
        if (($types['Produkt'] ?? 0) >= 2) {
            return 'Keine Kategorieseite im Wettbewerb: anlegen oder stärken.';
        }

        return 'Top-URL behalten, die anderen darauf verlinken.';
    }
}
