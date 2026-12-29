<?php

declare(strict_types=1);

namespace App\DataForSeo;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Lesende Listen auf den DataForSEO-Tabellen: eigene und fremde Keywords, KI-Sichtbarkeit, Lücken,
 * Backlinks, verlorene Links und Keyword-Ideen. Kein Aufruf der DataForSEO-API, keine Kosten.
 */
final class KeywordRepository
{
    public const LIMITS = [50, 100, 300, 500];

    /** Erlaubte Positionsbänder der Lücken-Liste (Obergrenze der Konkurrenz-Position). */
    public const GAP_BANDS = ['top10' => 10, 'top20' => 20, 'top50' => 50, 'all' => null];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Eigene Keywords über alle Märkte. Ein Keyword in mehreren Märkten erscheint als mehrere Zeilen,
     * direkt untereinander (sortiert nach dem stärksten Wert je Keyword). „potential“ liest den
     * Snapshot ohne Verlauf.
     *
     * @return list<array<string, mixed>>
     */
    public function own(string $tenant, bool $potential, string $sort, int $limit): array
    {
        $dwh = Schema::dwh($tenant);
        [$rank, $direction, $order] = $this->ordering($sort, '');
        if ($potential) {
            $inner = \sprintf('SELECT *, %s AS kw_rank FROM %s.dataforseo_keywords_potential', $rank, $dwh);
            $columns = 'keyword, sales_channel, url, position, search_volume, competition, cpc, keyword_difficulty, date, NULL::int AS previous_position, false AS is_new, false AS is_up, false AS is_down, NULL::text AS search_intent';
        } else {
            $inner = \sprintf(
                'SELECT *, %s AS kw_rank FROM (
                     SELECT DISTINCT ON (keyword, sales_channel) keyword, sales_channel, url, position, search_volume, competition, cpc,
                            keyword_difficulty, previous_position, is_new, is_up, is_down, search_intent, date
                     FROM %s.dataforseo_keywords ORDER BY keyword, sales_channel, date DESC
                 ) latest',
                $rank,
                $dwh,
            );
            $columns = 'keyword, sales_channel, url, position, search_volume, competition, cpc, keyword_difficulty, previous_position, is_new, is_up, is_down, search_intent, date';
        }

        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT %s FROM (%s) ranked ORDER BY kw_rank %s NULLS LAST, keyword, %s %s NULLS LAST LIMIT %d', $columns, $inner, $direction, $order, $direction, $limit),
        );
    }

    /**
     * Keywords eines Konkurrenten (über base_url) in allen hinterlegten Märkten.
     *
     * @return list<array<string, mixed>>
     */
    public function competitor(string $tenant, string $baseUrl, bool $potential, string $sort, int $limit): array
    {
        $dwh = Schema::dwh($tenant);
        [$rank, $direction, $order] = $this->ordering($sort, 'ck.');
        $table = $potential ? 'dataforseo_competitor_keywords_potential' : 'dataforseo_competitor_keywords';

        return $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT keyword, sales_channel, url, position, search_volume, competition, cpc FROM (
                     SELECT ck.keyword, cs.sales_channel, ck.url, ck.position, ck.search_volume, ck.competition, ck.cpc, %1$s AS kw_rank
                     FROM %2$s.%3$s ck JOIN %2$s.dataforseo_competitor_sources cs ON cs.id = ck.competitor_id
                     WHERE cs.base_url = ?
                 ) ranked ORDER BY kw_rank %4$s NULLS LAST, keyword, %5$s %4$s NULLS LAST LIMIT %6$d',
                $rank,
                $dwh,
                $table,
                $direction,
                $order,
                $limit,
            ),
            [$baseUrl],
        );
    }

    /**
     * Konkurrenten mit ihren Märkten (aktive und bestätigte), für die Auswahl der Konkurrenz-Ansicht.
     *
     * @return list<array{competitor: string, base_url: string}>
     */
    public function competitorChoices(string $tenant): array
    {
        /** @var list<array{competitor: string, base_url: string}> $rows */
        $rows = $this->connection->fetchAllAssociative(
            \sprintf("SELECT competitor, base_url FROM %s.dataforseo_competitor_sources WHERE status = 'confirmed' GROUP BY competitor, base_url ORDER BY lower(competitor)", Schema::dwh($tenant)),
        );

        return $rows;
    }

    /**
     * Wie viele verschiedene Konkurrenten ein Keyword haben (lower(keyword) => Anzahl).
     *
     * @return array<string, int>
     */
    public function competitorCounts(string $tenant): array
    {
        $out = [];
        foreach ($this->connection->fetchAllAssociative(\sprintf('SELECT lower(keyword) AS kw, count(DISTINCT competitor_id) AS n FROM %s.dataforseo_competitor_keywords GROUP BY lower(keyword)', Schema::dwh($tenant))) as $row) {
            $out[(string) $row['kw']] = (int) $row['n'];
        }

        return $out;
    }

    /**
     * Alle eigenen Keywords in Kleinschreibung (für den Hinweis „auch bei dir aktiv“).
     *
     * @return array<string, true>
     */
    public function ownSet(string $tenant): array
    {
        $out = [];
        foreach ($this->connection->fetchFirstColumn(\sprintf('SELECT DISTINCT lower(keyword) FROM %s.dataforseo_keywords', Schema::dwh($tenant))) as $kw) {
            $out[(string) $kw] = true;
        }

        return $out;
    }

    /**
     * Neueste KI-Prüfung je (keyword, Markt), Schlüssel „keyword|markt“ in Kleinschreibung.
     *
     * @return array<string, array<string, mixed>>
     */
    public function aiByKeyword(string $tenant): array
    {
        $out = [];
        foreach ($this->connection->fetchAllAssociative(
            \sprintf('SELECT DISTINCT ON (lower(keyword), sales_channel) lower(keyword) AS kw, sales_channel, date, ai_overview_present, cited, competitor_domains_cited
                      FROM %s.dataforseo_ai_citations ORDER BY lower(keyword), sales_channel, date DESC', Schema::dwh($tenant)),
        ) as $row) {
            $row['competitor_domains_cited'] = self::pgArray($row['competitor_domains_cited']);
            $out[$row['kw'].'|'.$row['sales_channel']] = $row;
        }

        return $out;
    }

    /**
     * Keywords, bei denen die neueste Prüfung eine KI-Antwort gefunden hat, nach Suchvolumen.
     *
     * @return list<array<string, mixed>>
     */
    public function aiKeywords(string $tenant): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf('SELECT DISTINCT ON (lower(c.keyword), c.sales_channel) c.keyword, c.sales_channel, c.date, c.ai_overview_present, c.cited, c.competitor_domains_cited, k.search_volume, k.position
                      FROM %1$s.dataforseo_ai_citations c
                      LEFT JOIN LATERAL (SELECT search_volume, position FROM %1$s.dataforseo_keywords k2 WHERE lower(k2.keyword) = lower(c.keyword) AND k2.sales_channel = c.sales_channel ORDER BY k2.date DESC LIMIT 1) k ON true
                      ORDER BY lower(c.keyword), c.sales_channel, c.date DESC', Schema::dwh($tenant)),
        );
        // Filter after DISTINCT ON: an old positive row must not hide a newer negative check.
        $rows = array_values(array_filter($rows, static fn (array $r): bool => (bool) $r['ai_overview_present']));
        $rows = array_map(static function (array $r): array {
            $r['competitor_domains_cited'] = self::pgArray($r['competitor_domains_cited']);

            return $r;
        }, $rows);
        usort($rows, static fn (array $a, array $b): int => ((int) $b['search_volume']) <=> ((int) $a['search_volume']));

        return $rows;
    }

    /**
     * Fragen, Antworten, Modelle und Quellen der neuesten Woche für ein Keyword in einem Markt.
     *
     * @return list<array<string, mixed>>
     */
    public function aiItems(string $tenant, string $keyword, string $channel): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf('SELECT item_index, model_name, question, answer, sources, date FROM %1$s.dataforseo_ai_citation_items
                      WHERE lower(keyword) = lower(?) AND sales_channel = ?
                        AND date = (SELECT MAX(date) FROM %1$s.dataforseo_ai_citation_items WHERE lower(keyword) = lower(?) AND sales_channel = ?)
                      ORDER BY item_index', Schema::dwh($tenant)),
            [$keyword, $channel, $keyword, $channel],
        );

        return array_map(static function (array $r): array {
            $r['sources'] = self::pgArray($r['sources']);

            return $r;
        }, $rows);
    }

    /**
     * Eigene Treffer eines einzelnen Keywords, neuester Stand je Markt.
     *
     * @return list<array<string, mixed>>
     */
    public function ownHits(string $tenant, string $keyword): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT DISTINCT ON (sales_channel) keyword, sales_channel, url, position, search_volume, competition, cpc, keyword_difficulty, previous_position, is_new, is_up, is_down, date
                      FROM %s.dataforseo_keywords WHERE lower(keyword) = lower(?) ORDER BY sales_channel, date DESC', Schema::dwh($tenant)),
            [$keyword],
        );
    }

    /**
     * Konkurrenten-Treffer eines Keywords, je Konkurrent gruppiert.
     *
     * @return list<array{competitor: string, base_url: string, hits: list<array<string, mixed>>}>
     */
    public function competitorHits(string $tenant, string $keyword): array
    {
        $grouped = [];
        foreach ($this->connection->fetchAllAssociative(
            \sprintf('SELECT cs.competitor, cs.base_url, cs.sales_channel, ck.url, ck.position, ck.search_volume, ck.competition, ck.cpc
                      FROM %1$s.dataforseo_competitor_keywords ck JOIN %1$s.dataforseo_competitor_sources cs ON cs.id = ck.competitor_id
                      WHERE lower(ck.keyword) = lower(?) ORDER BY cs.competitor, cs.sales_channel', Schema::dwh($tenant)),
            [$keyword],
        ) as $row) {
            $grouped[$row['base_url']] ??= ['competitor' => (string) $row['competitor'], 'base_url' => (string) $row['base_url'], 'hits' => []];
            $grouped[$row['base_url']]['hits'][] = $row;
        }

        return array_values($grouped);
    }

    /**
     * Offene Kannibalisierungs-Opportunities zu diesem Keyword (reiner Hinweis).
     *
     * @return list<array<string, mixed>>
     */
    public function cannibalization(string $tenant, string $keyword): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf("SELECT id, locale, url, avg_position, impressions, ctr FROM %s.cf_seo_opportunities
                      WHERE lower(keyword) = lower(?) AND opportunity_type = 'cannibalization' AND status = 'new' ORDER BY impressions DESC NULLS LAST", Schema::cf($tenant)),
            [$keyword],
        );
    }

    /**
     * Keywords, für die ein Konkurrent rankt, wir aber nie.
     *
     * @return list<array<string, mixed>>
     */
    public function gaps(string $tenant, string $band, string $sort, int $limit): array
    {
        $max = self::GAP_BANDS[$band] ?? null;
        $order = 'position' === $sort ? 'g.competitor_position ASC' : 'g.search_volume DESC';

        return $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT g.sales_channel, g.keyword, cs.competitor, cs.base_url, g.competitor_position, g.competitor_url, g.search_volume, g.competition, g.cpc
                 FROM %1$s.dataforseo_keyword_gaps g JOIN %1$s.dataforseo_competitor_sources cs ON cs.id = g.competitor_id
                 %2$s ORDER BY %3$s NULLS LAST LIMIT %4$d',
                Schema::dwh($tenant),
                null === $max ? '' : 'WHERE g.competitor_position <= '.$max,
                $order,
                $limit,
            ),
        );
    }

    /**
     * Linkprofil der eigenen Domains und der Konkurrenten, eigene zuerst.
     *
     * @return list<array<string, mixed>>
     */
    public function backlinks(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT s.domain, s.sales_channel, s.competitor_id, cs.competitor, s.rank, s.backlinks, s.referring_domains, s.referring_main_domains,
                             s.referring_domains_nofollow, (s.referring_domains - s.referring_domains_nofollow) AS referring_domains_dofollow,
                             s.referring_pages, s.referring_ips, s.backlinks_spam_score, s.broken_backlinks, s.broken_pages, s.first_seen, s.fetched_at
                      FROM %1$s.dataforseo_backlinks_summary s LEFT JOIN %1$s.dataforseo_competitor_sources cs ON cs.id = s.competitor_id
                      ORDER BY (s.sales_channel IS NULL), s.rank DESC NULLS LAST', Schema::dwh($tenant)),
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function lostBacklinks(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT domain, sales_channel, domain_from, url_from, url_to, anchor, dofollow, domain_from_rank, backlink_spam_score, first_seen, last_seen, fetched_at
                      FROM %s.dataforseo_backlinks_lost ORDER BY domain_from_rank DESC NULLS LAST, last_seen DESC NULLS LAST', Schema::dwh($tenant)),
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function ideas(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT sales_channel, keyword, search_volume, competition, cpc, keyword_difficulty, idea_method, seed_source, seed_keyword, depth, fetched_at
                      FROM %s.dataforseo_keyword_ideas ORDER BY search_volume DESC NULLS LAST, keyword', Schema::dwh($tenant)),
        );
    }

    /**
     * @return array{0: string, 1: string, 2: string} Rang-Ausdruck, Richtung, Sortierspalte
     */
    private function ordering(string $sort, string $prefix): array
    {
        if ('position' === $sort) {
            return [\sprintf('MIN(%sposition) OVER (PARTITION BY %skeyword)', $prefix, $prefix), 'ASC', 'position'];
        }

        return [\sprintf('MAX(%ssearch_volume) OVER (PARTITION BY %skeyword)', $prefix, $prefix), 'DESC', 'search_volume'];
    }

    /**
     * Postgres-Textarray (`{a,"b c"}`) als Liste.
     *
     * @return list<string>
     */
    private static function pgArray(mixed $value): array
    {
        if (!\is_string($value) || '' === $value || '{}' === $value) {
            return [];
        }

        return array_values(array_filter(array_map('strval', str_getcsv(trim($value, '{}'), ',', '"', '')), static fn (string $v): bool => '' !== $v && 'NULL' !== $v));
    }
}
