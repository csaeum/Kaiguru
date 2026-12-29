<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Seite „Technisches SEO“: verwaiste Seiten, kaputte externe Links und Filter-URLs.
 */
final class TechnicalSeoRepository
{
    public const LIST_LIMIT = 100;

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Stand des letzten Sitecrawls. „actionable“ sind verwaiste Seiten ohne fremden Canonical,
     * nur aus ihnen entstehen Opportunities.
     *
     * @return array{pages: int, orphans: int, actionable: int, unhandled: int, in_progress: int, crawled_at: ?string}
     */
    public function orphanCounts(string $tenant, ?string $channel): array
    {
        $dwh = Schema::dwh($tenant);
        $actionable = $this->actionable($dwh);
        $row = $this->connection->fetchAssociative(\sprintf(
            "SELECT count(*) AS pages,
                    count(*) FILTER (WHERE p.crawl_depth IS NULL) AS orphans,
                    count(*) FILTER (WHERE p.crawl_depth IS NULL AND %1\$s) AS actionable,
                    count(*) FILTER (WHERE p.crawl_depth IS NULL AND %1\$s AND NOT EXISTS (
                        SELECT 1 FROM %3\$s.cf_seo_opportunities o
                        WHERE o.url = p.url AND o.opportunity_type = 'orphan_page' AND o.status NOT IN ('new', 'resolved'))) AS unhandled,
                    count(*) FILTER (WHERE p.crawl_depth IS NULL AND EXISTS (
                        SELECT 1 FROM %3\$s.cf_seo_opportunities o
                        WHERE o.url = p.url AND o.opportunity_type = 'orphan_page' AND o.status = 'accepted' AND o.task_id IS NOT NULL)) AS in_progress,
                    max(p.crawled_at)::text AS crawled_at
             FROM %2\$s.site_pages p%4\$s",
            $actionable,
            $dwh,
            Schema::cf($tenant),
            null === $channel ? '' : ' WHERE p.sales_channel = ?',
        ), null === $channel ? [] : [$channel]) ?: [];

        return [
            'pages' => (int) ($row['pages'] ?? 0),
            'orphans' => (int) ($row['orphans'] ?? 0),
            'actionable' => (int) ($row['actionable'] ?? 0),
            'unhandled' => (int) ($row['unhandled'] ?? 0),
            'in_progress' => (int) ($row['in_progress'] ?? 0),
            'crawled_at' => isset($row['crawled_at']) ? (string) $row['crawled_at'] : null,
        ];
    }

    /**
     * Verwaiste Seiten mit dem Stand ihrer Opportunity und Aufgabe, unbearbeitete zuerst.
     *
     * @return list<array<string, mixed>>
     */
    public function orphanPages(string $tenant, ?string $channel): array
    {
        $dwh = Schema::dwh($tenant);

        return $this->connection->fetchAllAssociative(\sprintf(
            "SELECT p.sales_channel AS channel, p.url, o.status AS opportunity_status, t.status AS task_status, t.id AS task_id
             FROM %1\$s.site_pages p
             LEFT JOIN %2\$s.cf_seo_opportunities o ON o.url = p.url AND o.opportunity_type = 'orphan_page'
             LEFT JOIN %2\$s.cf_tasks t ON t.id = o.task_id AND t.deleted_at IS NULL
             WHERE p.crawl_depth IS NULL AND %3\$s%4\$s
             ORDER BY (o.status IS NULL) DESC, p.sales_channel, p.url
             LIMIT %5\$d",
            $dwh,
            Schema::cf($tenant),
            $this->actionable($dwh),
            null === $channel ? '' : ' AND p.sales_channel = ?',
            self::LIST_LIMIT,
        ), null === $channel ? [] : [$channel]);
    }

    /**
     * @return array{links: int, targets: int, sources: int}
     */
    public function brokenLinkCounts(string $tenant, ?string $channel): array
    {
        $row = $this->connection->fetchAssociative(\sprintf(
            'SELECT count(*) AS links, count(DISTINCT target_url) AS targets, count(DISTINCT source_url) AS sources FROM %s.site_broken_external_links%s',
            Schema::dwh($tenant),
            null === $channel ? '' : ' WHERE sales_channel = ?',
        ), null === $channel ? [] : [$channel]) ?: [];

        return ['links' => (int) ($row['links'] ?? 0), 'targets' => (int) ($row['targets'] ?? 0), 'sources' => (int) ($row['sources'] ?? 0)];
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function brokenLinks(string $tenant, ?string $channel): array
    {
        return $this->connection->fetchAllAssociative(\sprintf(
            'SELECT sales_channel AS channel, source_url, target_url, target_status FROM %s.site_broken_external_links%s ORDER BY target_url, source_url LIMIT %d',
            Schema::dwh($tenant),
            null === $channel ? '' : ' WHERE sales_channel = ?',
            self::LIST_LIMIT,
        ), null === $channel ? [] : [$channel]);
    }

    /**
     * Filter- und Parameter-URLs am letzten Stichtag.
     *
     * @return array{date: ?string, gsc: int, gsc_total: int, also_crawled: int}
     */
    public function filterUrls(string $tenant, ?string $channel): array
    {
        $table = Schema::dwh($tenant).'.site_filter_url_history';
        $row = $this->connection->fetchAssociative(\sprintf(
            'SELECT max(date)::text AS date, coalesce(sum(gsc_filter_count), 0) AS gsc, coalesce(sum(gsc_total), 0) AS gsc_total,
                    coalesce(sum(gsc_filter_also_crawled), 0) AS also_crawled
             FROM %1$s WHERE date = (SELECT max(date) FROM %1$s)%2$s',
            $table,
            null === $channel ? '' : ' AND sales_channel = ?',
        ), null === $channel ? [] : [$channel]) ?: [];

        return [
            'date' => isset($row['date']) ? (string) $row['date'] : null,
            'gsc' => (int) ($row['gsc'] ?? 0),
            'gsc_total' => (int) ($row['gsc_total'] ?? 0),
            'also_crawled' => (int) ($row['also_crawled'] ?? 0),
        ];
    }

    /**
     * @return array<string, array<string, float>> Reihenname => Tag => Wert
     */
    public function orphanHistory(string $tenant, ?string $channel, Period $period): array
    {
        return $this->history($tenant, 'site_orphan_history', [
            'Verwaist gesamt' => 'orphan_total',
            'Wird Opportunity' => 'orphan_actionable',
            'Laut Search Console trotzdem bekannt' => 'orphan_gsc_known',
        ], $channel, $period);
    }

    /**
     * @return array<string, array<string, float>>
     */
    public function brokenLinkHistory(string $tenant, ?string $channel, Period $period): array
    {
        return $this->history($tenant, 'site_broken_external_link_history', ['Kaputte externe Links' => 'broken_count'], $channel, $period);
    }

    /**
     * @return array<string, array<string, float>>
     */
    public function filterUrlHistory(string $tenant, ?string $channel, Period $period): array
    {
        return $this->history($tenant, 'site_filter_url_history', [
            'Im eigenen Sitecrawl' => 'sitecrawl_filter_count',
            'Laut Search Console' => 'gsc_filter_count',
        ], $channel, $period);
    }

    private function actionable(string $dwh): string
    {
        return \sprintf("(p.canonical_url IS NULL OR p.canonical_url = '' OR %1\$s.normalize_url(p.canonical_url) = %1\$s.normalize_url(p.url))", $dwh);
    }

    /**
     * @param array<string, string> $columns Reihenname => Spalte (feste Werte aus dieser Klasse)
     *
     * @return array<string, array<string, float>>
     */
    private function history(string $tenant, string $table, array $columns, ?string $channel, Period $period): array
    {
        $sums = implode(', ', array_map(static fn (string $c): string => \sprintf('sum(%1$s) AS %1$s', $c), $columns));
        $rows = $this->connection->fetchAllAssociative(\sprintf(
            'SELECT date::text AS day, %s FROM %s.%s WHERE date BETWEEN ? AND ?%s GROUP BY date ORDER BY date',
            $sums,
            Schema::dwh($tenant),
            $table,
            null === $channel ? '' : ' AND sales_channel = ?',
        ), array_merge($period->bounds(), null === $channel ? [] : [$channel]));

        $series = [];
        foreach ($rows as $row) {
            foreach ($columns as $name => $column) {
                if (null !== $row[$column]) {
                    $series[$name][(string) $row['day']] = (float) $row[$column];
                }
            }
        }

        return $series;
    }
}
