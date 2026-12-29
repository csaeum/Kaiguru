<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der DataForSEO-Seite: Sichtbarkeit, Keyword-Rankings, Konkurrenz, Keyword-Lücken und Backlinks.
 */
final class DataForSeoChartRepository
{
    /** Erlaubte Schwellen der Lücken-Auswertung, Wert ist der Spaltenname. */
    public const GAP_BANDS = ['top10' => 'gap_count_top10', 'top20' => 'gap_count_top20', 'top50' => 'gap_count_top50', 'all' => 'gap_count_all'];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Eigener Sichtbarkeitsindex (aktuelle Formel) und der DataForSEO-ETV je Tag. Beide werden mit
     * unterschiedlichem Takt befüllt, deshalb kann ein Tag nur eine der beiden Zahlen haben.
     *
     * @return list<array{d: string, index: ?float, etv: ?float}>
     */
    public function visibility(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, max(visibility_score_current) AS idx, max(dataforseo_etv) AS etv FROM %s.own_visibility_index
                 WHERE sales_channel = ? AND formula_version = 1 AND date BETWEEN ? AND ?
                 GROUP BY date ORDER BY date',
                Schema::dwh($tenant),
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'],
            'index' => null === $r['idx'] ? null : (float) $r['idx'],
            'etv' => null === $r['etv'] ? null : (float) $r['etv'],
        ], $rows);
    }

    /**
     * Rankings des neuesten Laufs, nach Suchvolumen sortiert.
     *
     * @return list<array{keyword: string, url: ?string, position: ?int, previous: ?int, is_new: bool, is_up: bool, is_down: bool, volume: ?int, difficulty: ?int}>
     */
    public function rankings(string $tenant, string $channel, int $limit = 50): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT keyword, url, position, previous_position, is_new, is_up, is_down, search_volume, keyword_difficulty
                 FROM %1$s.dataforseo_keywords
                 WHERE sales_channel = ? AND date = (SELECT max(date) FROM %1$s.dataforseo_keywords WHERE sales_channel = ?)
                 ORDER BY search_volume DESC NULLS LAST LIMIT %2$d',
                Schema::dwh($tenant),
                $limit,
            ),
            [$channel, $channel],
        );

        return array_map(static fn (array $r): array => [
            'keyword' => (string) $r['keyword'],
            'url' => null === $r['url'] ? null : (string) $r['url'],
            'position' => null === $r['position'] ? null : (int) $r['position'],
            'previous' => null === $r['previous_position'] ? null : (int) $r['previous_position'],
            'is_new' => (bool) $r['is_new'],
            'is_up' => (bool) $r['is_up'],
            'is_down' => (bool) $r['is_down'],
            'volume' => null === $r['search_volume'] ? null : (int) $r['search_volume'],
            'difficulty' => null === $r['keyword_difficulty'] ? null : (int) $r['keyword_difficulty'],
        ], $rows);
    }

    /**
     * Bewegung des neuesten Laufs gegenüber dem vorherigen.
     *
     * @return array{new: int, up: int, down: int}
     */
    public function movement(string $tenant, string $channel): array
    {
        $row = $this->connection->fetchAssociative(
            \sprintf(
                'SELECT count(*) FILTER (WHERE is_new) AS n, count(*) FILTER (WHERE is_up) AS u, count(*) FILTER (WHERE is_down) AS d
                 FROM %1$s.dataforseo_keywords
                 WHERE sales_channel = ? AND date = (SELECT max(date) FROM %1$s.dataforseo_keywords WHERE sales_channel = ?)',
                Schema::dwh($tenant),
            ),
            [$channel, $channel],
        );

        return ['new' => (int) ($row['n'] ?? 0), 'up' => (int) ($row['u'] ?? 0), 'down' => (int) ($row['d'] ?? 0)];
    }

    /**
     * @return list<array{competitor: string, keyword: string, url: ?string, position: ?int, volume: ?int}>
     */
    public function competitorKeywords(string $tenant, string $channel, int $limit = 50): array
    {
        $schema = Schema::dwh($tenant);
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT cs.competitor, ck.keyword, ck.url, ck.position, ck.search_volume
                 FROM %1$s.dataforseo_competitor_keywords ck JOIN %1$s.dataforseo_competitor_sources cs ON cs.id = ck.competitor_id
                 WHERE cs.sales_channel = ? ORDER BY ck.search_volume DESC NULLS LAST LIMIT %2$d',
                $schema,
                $limit,
            ),
            [$channel],
        );

        return array_map(static fn (array $r): array => [
            'competitor' => (string) $r['competitor'], 'keyword' => (string) $r['keyword'],
            'url' => null === $r['url'] ? null : (string) $r['url'],
            'position' => null === $r['position'] ? null : (int) $r['position'],
            'volume' => null === $r['search_volume'] ? null : (int) $r['search_volume'],
        ], $rows);
    }

    /**
     * Anzahl Lücken-Keywords je Tag für eine Positions-Schwelle (Schlüssel aus {@see self::GAP_BANDS}).
     *
     * @return array<string, float>
     */
    public function gaps(string $tenant, string $channel, string $band, Period $period): array
    {
        $column = self::GAP_BANDS[$band] ?? self::GAP_BANDS['top10'];
        $out = [];
        foreach ($this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, %2$s AS v FROM %1$s.dataforseo_keyword_gap_index
                 WHERE sales_channel = ? AND date BETWEEN ? AND ? ORDER BY date',
                Schema::dwh($tenant),
                $column,
            ),
            [$channel, ...$period->bounds()],
        ) as $r) {
            $out[(string) $r['d']] = (float) $r['v'];
        }

        return $out;
    }

    /**
     * Backlink-Kennzahl je Domain und Monat.
     *
     * @param 'referring_domains'|'backlinks' $metric
     *
     * @return array<string, array<string, float>> Domain => Datum => Wert
     */
    public function backlinks(string $tenant, string $metric, Period $period): array
    {
        $column = 'backlinks' === $metric ? 'backlinks' : 'referring_domains';
        $out = [];
        foreach ($this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, domain, max(%2$s) AS v FROM %1$s.dataforseo_backlinks_index
                 WHERE date BETWEEN ? AND ? GROUP BY date, domain ORDER BY date, domain',
                Schema::dwh($tenant),
                $column,
            ),
            $period->bounds(),
        ) as $r) {
            $out[(string) $r['domain']][(string) $r['d']] = (float) $r['v'];
        }

        return $out;
    }

    /**
     * Neue und verlorene verweisende Domains je eigener Domain und Monat (verlorene als negativer Wert).
     *
     * @return array<string, array<string, float>> Beschriftung => Datum => Wert
     */
    public function backlinkFlow(string $tenant, Period $period): array
    {
        $out = [];
        foreach ($this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, domain, new_referring_domains AS n, lost_referring_domains AS l FROM %s.dataforseo_backlinks_lost_index
                 WHERE date BETWEEN ? AND ? ORDER BY date, domain',
                Schema::dwh($tenant),
            ),
            $period->bounds(),
        ) as $r) {
            $out[$r['domain'].' – neu'][(string) $r['d']] = (float) $r['n'];
            $out[$r['domain'].' – verloren'][(string) $r['d']] = -(float) $r['l'];
        }

        return $out;
    }
}
