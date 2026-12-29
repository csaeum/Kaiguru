<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Search-Console-Seite: Tagesverlauf je Markt und die meistgeklickten Suchanfragen.
 */
final class SearchConsoleChartRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Tageswerte eines Marktes. CTR und Position sind Mittel der URL-Zeilen.
     *
     * @return list<array{d: string, clicks: float, impressions: float, ctr: float, position: float}>
     */
    public function daily(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, sum(clicks) AS clicks, sum(impressions) AS impressions, avg(ctr) AS ctr, avg(avg_position) AS position
                 FROM %s.gsc_page_metrics
                 WHERE sales_channel = ? AND date BETWEEN ? AND ?
                 GROUP BY date ORDER BY date',
                Schema::dwh($tenant),
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'],
            'clicks' => (float) $r['clicks'],
            'impressions' => (float) $r['impressions'],
            'ctr' => (float) $r['ctr'],
            'position' => (float) $r['position'],
        ], $rows);
    }

    /**
     * Top-Suchanfragen je Query und URL nach Klicks.
     *
     * @return list<array{query: string, url: string, clicks: int, impressions: int, position: float}>
     */
    public function topQueries(string $tenant, string $channel, Period $period, int $limit = 50): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT query, url, sum(clicks) AS clicks, sum(impressions) AS impressions, avg(avg_position) AS position
                 FROM %s.gsc_page_queries
                 WHERE sales_channel = ? AND date BETWEEN ? AND ?
                 GROUP BY query, url ORDER BY sum(clicks) DESC, sum(impressions) DESC LIMIT %d',
                Schema::dwh($tenant),
                $limit,
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'query' => (string) $r['query'],
            'url' => (string) $r['url'],
            'clicks' => (int) $r['clicks'],
            'impressions' => (int) $r['impressions'],
            'position' => (float) $r['position'],
        ], $rows);
    }

    /**
     * Bing: Tageswerte. CTR aus Summen, Position als nach Impressionen gewichtetes Mittel der Suchanfragen.
     *
     * @return list<array{d: string, clicks: float, impressions: float, ctr: float, position: float}>
     */
    public function bingDaily(string $tenant, string $channel, Period $period): array
    {
        $schema = Schema::dwh($tenant);
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT d.date::text AS d, d.clicks, d.impressions,
                        (SELECT sum(q.avg_impression_position * q.impressions) / NULLIF(sum(q.impressions) FILTER (WHERE q.avg_impression_position IS NOT NULL), 0)
                         FROM %1$s.bing_queries q WHERE q.sales_channel = d.sales_channel AND q.date = d.date) AS position
                 FROM %1$s.bing_daily d
                 WHERE d.sales_channel = ? AND d.date BETWEEN ? AND ?
                 ORDER BY d.date',
                $schema,
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'],
            'clicks' => (float) $r['clicks'],
            'impressions' => (float) $r['impressions'],
            'ctr' => (float) $r['impressions'] > 0 ? (float) $r['clicks'] / (float) $r['impressions'] : 0.0,
            'position' => (float) $r['position'],
        ], $rows);
    }

    /**
     * Bing: Top-Suchanfragen nach Klicks (Bing liefert keine Kombination aus Suchanfrage und Seite).
     *
     * @return list<array{query: string, url: string, clicks: int, impressions: int, position: float}>
     */
    public function bingTopQueries(string $tenant, string $channel, Period $period, int $limit = 50): array
    {
        return $this->bingTop('query', 'bing_queries', $tenant, $channel, $period, $limit);
    }

    /**
     * Bing: Top-Seiten nach Klicks.
     *
     * @return list<array{query: string, url: string, clicks: int, impressions: int, position: float}>
     */
    public function bingTopPages(string $tenant, string $channel, Period $period, int $limit = 50): array
    {
        return $this->bingTop('url', 'bing_pages', $tenant, $channel, $period, $limit);
    }

    /**
     * Bing: Crawl-Statistik des Bingbot je Tag.
     *
     * @return list<array{d: string, crawled: float, errors: float, indexed: float}>
     */
    public function bingCrawl(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, crawled_pages, crawl_errors, in_index
                 FROM %s.bing_crawl_stats WHERE sales_channel = ? AND date BETWEEN ? AND ? ORDER BY date',
                Schema::dwh($tenant),
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'],
            'crawled' => (float) $r['crawled_pages'],
            'errors' => (float) $r['crawl_errors'],
            'indexed' => (float) $r['in_index'],
        ], $rows);
    }

    /**
     * @param 'query'|'url' $column
     *
     * @return list<array{query: string, url: string, clicks: int, impressions: int, position: float}>
     */
    private function bingTop(string $column, string $table, string $tenant, string $channel, Period $period, int $limit): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT %2$s AS label, sum(clicks) AS clicks, sum(impressions) AS impressions,
                        sum(avg_impression_position * impressions) / NULLIF(sum(impressions) FILTER (WHERE avg_impression_position IS NOT NULL), 0) AS position
                 FROM %1$s.%3$s
                 WHERE sales_channel = ? AND date BETWEEN ? AND ?
                 GROUP BY %2$s ORDER BY sum(clicks) DESC, sum(impressions) DESC LIMIT %4$d',
                Schema::dwh($tenant),
                $column,
                $table,
                $limit,
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'query' => 'query' === $column ? (string) $r['label'] : '',
            'url' => 'url' === $column ? (string) $r['label'] : '',
            'clicks' => (int) $r['clicks'],
            'impressions' => (int) $r['impressions'],
            'position' => (float) $r['position'],
        ], $rows);
    }
}
