<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Sichtbarkeits-Vergleichsseite: eigene Domains gegen aktiv abgefragte Konkurrenten.
 */
final class VisibilityCompareRepository
{
    /** Sichtbarkeitsbasis: aktuell (wo die Domain heute rankt) oder Potenzial (höchstes Suchvolumen). */
    public const BASES = ['current', 'potential'];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Aktive Konkurrenten eines Marktes mit Keyword-Limit, die tatsächlich abgefragt werden.
     *
     * @return array<int, string> id => Beschriftung
     */
    public function competitors(string $tenant, string $channel): array
    {
        $out = [];
        foreach ($this->connection->fetchAllAssociative(\sprintf(
            "SELECT id, competitor || ' (' || sales_channel || ')' AS label FROM %s.dataforseo_competitor_sources
             WHERE active AND keyword_limit > 0 AND sales_channel = ? ORDER BY competitor",
            Schema::dwh($tenant),
        ), [$channel]) as $r) {
            $out[(int) $r['id']] = (string) $r['label'];
        }

        return $out;
    }

    /**
     * DataForSEO-ETV je Domain und Tag: die eigene Domain eines Marktes und dessen aktive Konkurrenten.
     *
     * @return array<string, array<string, float>> Beschriftung => Tag => ETV
     */
    public function etv(string $tenant, string $channel, Period $period): array
    {
        $schema = Schema::dwh($tenant);
        $out = [];
        foreach ($this->connection->fetchAllAssociative(
            "SELECT d, label, v FROM (
                SELECT date::text AS d, 'Eigene Domain (' || sales_channel || ')' AS label, max(dataforseo_etv) AS v
                FROM {$schema}.own_visibility_index
                WHERE dataforseo_etv IS NOT NULL AND sales_channel = ? AND date BETWEEN ? AND ? GROUP BY date, sales_channel
                UNION ALL
                SELECT v.date::text, cs.competitor || ' (' || cs.sales_channel || ')', max(v.dataforseo_etv)
                FROM {$schema}.dataforseo_competitor_visibility_index v
                JOIN {$schema}.dataforseo_competitor_sources cs ON cs.id = v.competitor_id
                WHERE cs.active AND cs.keyword_limit > 0 AND cs.sales_channel = ? AND v.dataforseo_etv IS NOT NULL AND v.date BETWEEN ? AND ?
                GROUP BY v.date, cs.competitor, cs.sales_channel
             ) x ORDER BY d",
            [$channel, ...$period->bounds(), $channel, ...$period->bounds()],
        ) as $r) {
            $out[(string) $r['label']][(string) $r['d']] = (float) $r['v'];
        }

        return $out;
    }

    /**
     * Aktuellster Wert je Domain (eigene Domain des Marktes und dessen aktive Konkurrenten), absteigend nach Score.
     *
     * @return list<array{domain: string, score: ?float, keywords: ?int, volume: ?int}>
     */
    public function latest(string $tenant, string $basis, string $channel): array
    {
        $b = $this->basis($basis);
        $schema = Schema::dwh($tenant);
        $rows = $this->connection->fetchAllAssociative(
            "SELECT domain, score, kw, vol FROM (
                SELECT 'Eigene Domain (' || o.sales_channel || ')' AS domain, o.visibility_score_{$b} AS score, o.keyword_count_{$b} AS kw, o.total_search_volume_{$b} AS vol
                FROM {$schema}.own_visibility_index o
                JOIN (SELECT sales_channel, max(date) AS date FROM {$schema}.own_visibility_index WHERE visibility_score_{$b} IS NOT NULL GROUP BY sales_channel) l
                  ON l.sales_channel = o.sales_channel AND l.date = o.date
                WHERE o.formula_version = 1 AND o.sales_channel = ?
                UNION ALL
                SELECT cs.competitor || ' (' || cs.sales_channel || ')', v.visibility_score_{$b}, v.keyword_count_{$b}, v.total_search_volume_{$b}
                FROM {$schema}.dataforseo_competitor_visibility_index v
                JOIN {$schema}.dataforseo_competitor_sources cs ON cs.id = v.competitor_id
                JOIN (SELECT competitor_id, max(date) AS date FROM {$schema}.dataforseo_competitor_visibility_index WHERE visibility_score_{$b} IS NOT NULL GROUP BY competitor_id) l
                  ON l.competitor_id = v.competitor_id AND l.date = v.date
                WHERE cs.active AND cs.keyword_limit > 0 AND cs.sales_channel = ?
             ) x ORDER BY score DESC NULLS LAST",
            [$channel, $channel],
        );

        return array_map(static fn (array $r): array => [
            'domain' => (string) $r['domain'],
            'score' => null === $r['score'] ? null : (float) $r['score'],
            'keywords' => null === $r['kw'] ? null : (int) $r['kw'],
            'volume' => null === $r['vol'] ? null : (int) $r['vol'],
        ], $rows);
    }

    /**
     * Verlauf einer eigenen Domain: Score und Keyword-Anzahl je Tag.
     *
     * @return list<array{d: string, score: ?float, keywords: ?float}>
     */
    public function ownSeries(string $tenant, string $channel, string $basis, Period $period): array
    {
        $b = $this->basis($basis);
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, max(visibility_score_%2$s) AS score, max(keyword_count_%2$s) AS kw FROM %1$s.own_visibility_index
                 WHERE sales_channel = ? AND formula_version = 1 AND date BETWEEN ? AND ? GROUP BY date ORDER BY date',
                Schema::dwh($tenant),
                $b,
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'],
            'score' => null === $r['score'] ? null : (float) $r['score'],
            'keywords' => null === $r['kw'] ? null : (float) $r['kw'],
        ], $rows);
    }

    /**
     * Verlauf eines Konkurrenten: Score, Keyword-Anzahl und neu hinzugekommene Keywords je Tag.
     *
     * @return list<array{d: string, score: ?float, keywords: ?float, new: ?float}>
     */
    public function competitorSeries(string $tenant, int $competitorId, string $basis, Period $period): array
    {
        $b = $this->basis($basis);
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, visibility_score_%2$s AS score, keyword_count_%2$s AS kw, new_keyword_count AS new_kw
                 FROM %1$s.dataforseo_competitor_visibility_index
                 WHERE competitor_id = ? AND date BETWEEN ? AND ? ORDER BY date',
                Schema::dwh($tenant),
                $b,
            ),
            [$competitorId, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'],
            'score' => null === $r['score'] ? null : (float) $r['score'],
            'keywords' => null === $r['kw'] ? null : (float) $r['kw'],
            'new' => null === $r['new_kw'] ? null : (float) $r['new_kw'],
        ], $rows);
    }

    private function basis(string $basis): string
    {
        return \in_array($basis, self::BASES, true) ? $basis : 'current';
    }
}
