<?php

declare(strict_types=1);

namespace App\Competitor;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Konkurrenten je Markt aus der DataForSEO-Erkennung und ihre Bewertung durch den Menschen.
 *
 * Der Status entscheidet, wer wöchentlich abgefragt wird. Das Keyword-Limit wird beim
 * Statuswechsel mitgezogen, damit auch ältere Pipelines (Filter `keyword_limit > 0`) dasselbe tun.
 */
final class CompetitorRepository
{
    public const STATUSES = ['candidate', 'confirmed', 'rejected'];

    /** Limit für einen frisch übernommenen Konkurrenten, wie bei den bisher eingerichteten. */
    public const DEFAULT_KEYWORD_LIMIT = 20;

    /** Höchster Wert, den die Pipeline annimmt (`capped_limit()` kappt bei 1000). */
    public const MAX_KEYWORD_LIMIT = 1000;

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Neu heißt: als Kandidat angelegt nach der letzten Entscheidung eines Menschen.
     *
     * @return list<array<string, mixed>>
     */
    public function list(string $tenant, string $status, ?string $channel): array
    {
        $table = Schema::dwh($tenant).'.dataforseo_competitor_sources';

        return $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT id, sales_channel, competitor, base_url, source, status, keyword_limit,
                        created_at, last_seen_at, status_changed_at,
                        intersections, avg_position, shared_etv, own_shared_etv, domain_etv, domain_keywords,
                        (status = 'candidate' AND created_at > coalesce(
                            (SELECT max(status_changed_at) FROM %1\$s WHERE status <> 'candidate'), '-infinity'
                        )) AS is_new
                 FROM %1\$s
                 WHERE active AND status = ? AND (?::text IS NULL OR sales_channel = ?)
                 ORDER BY intersections DESC NULLS LAST, competitor, sales_channel",
                $table,
            ),
            [$status, $channel, $channel],
        );
    }

    /**
     * @return array<string, int>
     */
    public function counts(string $tenant, ?string $channel): array
    {
        $rows = $this->connection->fetchAllKeyValue(
            \sprintf(
                'SELECT status, count(*) FROM %s.dataforseo_competitor_sources
                 WHERE active AND (?::text IS NULL OR sales_channel = ?) GROUP BY status',
                Schema::dwh($tenant),
            ),
            [$channel, $channel],
        );

        $counts = [];
        foreach (self::STATUSES as $status) {
            $counts[$status] = (int) ($rows[$status] ?? 0);
        }

        return $counts;
    }

    /**
     * Gibt false zurück, wenn es den Eintrag nicht gibt.
     */
    public function setStatus(string $tenant, int $id, string $status): bool
    {
        if (!\in_array($status, self::STATUSES, true)) {
            throw new \InvalidArgumentException('Unbekannter Status.');
        }

        $limit = 'confirmed' === $status
            ? \sprintf('CASE WHEN keyword_limit > 0 THEN keyword_limit ELSE %d END', self::DEFAULT_KEYWORD_LIMIT)
            : '0';

        return 1 === $this->connection->executeStatement(
            \sprintf(
                'UPDATE %s.dataforseo_competitor_sources
                 SET status = ?, keyword_limit = %s, status_changed_at = clock_timestamp()
                 WHERE id = ? AND active',
                Schema::dwh($tenant),
                $limit,
            ),
            [$status, $id],
        );
    }

    /**
     * Ändert das Limit eines übernommenen Konkurrenten. Gibt false zurück, wenn es den Eintrag nicht
     * gibt oder er nicht übernommen ist (dort bestimmt der Status, ob abgefragt wird).
     *
     * @throws \InvalidArgumentException bei einem Limit außerhalb von 1 bis MAX_KEYWORD_LIMIT
     */
    public function setLimit(string $tenant, int $id, int $limit): bool
    {
        self::assertLimit($limit);

        return 1 === $this->connection->executeStatement(
            \sprintf("UPDATE %s.dataforseo_competitor_sources SET keyword_limit = ? WHERE id = ? AND active AND status = 'confirmed'", Schema::dwh($tenant)),
            [$limit, $id],
        );
    }

    /**
     * Legt einen Konkurrenten von Hand für einen oder mehrere Märkte an. Das ist eine Entscheidung des
     * Menschen und gilt auch für einen früheren Kandidaten oder verworfenen Eintrag. Je Markt entsteht
     * eine eigene Zeile, weil Limit und Kosten je Markt getrennt anfallen.
     *
     * @param list<string> $channels
     *
     * @throws \InvalidArgumentException bei ungültiger Domain, leerer Marktliste oder falschem Limit
     */
    public function add(string $tenant, array $channels, string $name, string $baseUrl, int $limit): void
    {
        self::assertLimit($limit);
        $baseUrl = trim($baseUrl);
        $parts = parse_url($baseUrl);
        if (false === $parts || !\in_array($parts['scheme'] ?? '', ['http', 'https'], true) || '' === ($parts['host'] ?? '')) {
            throw new \InvalidArgumentException('Die Domain muss mit http:// oder https:// beginnen, zum Beispiel https://www.beispiel.de.');
        }
        if ([] === $channels) {
            throw new \InvalidArgumentException('Mindestens ein Markt muss gewählt sein.');
        }
        $name = '' === trim($name) ? $parts['host'] : trim($name);

        $sql = \sprintf(
            "INSERT INTO %s.dataforseo_competitor_sources (sales_channel, competitor, base_url, keyword_limit, status, status_changed_at)
             VALUES (?, ?, ?, ?, 'confirmed', clock_timestamp())
             ON CONFLICT (sales_channel, base_url) DO UPDATE
                SET competitor = EXCLUDED.competitor, keyword_limit = EXCLUDED.keyword_limit, active = true,
                    status = 'confirmed', status_changed_at = clock_timestamp()",
            Schema::dwh($tenant),
        );
        $this->connection->transactional(function () use ($sql, $channels, $name, $baseUrl, $limit): void {
            foreach ($channels as $channel) {
                $this->connection->executeStatement($sql, [$channel, $name, $baseUrl, $limit]);
            }
        });
    }

    /**
     * Löscht einen Eintrag endgültig. Gibt false zurück, wenn es ihn nicht gibt.
     */
    public function delete(string $tenant, int $id): bool
    {
        return 1 === $this->connection->executeStatement(
            \sprintf('DELETE FROM %s.dataforseo_competitor_sources WHERE id = ?', Schema::dwh($tenant)),
            [$id],
        );
    }

    private static function assertLimit(int $limit): void
    {
        if ($limit < 1 || $limit > self::MAX_KEYWORD_LIMIT) {
            throw new \InvalidArgumentException(\sprintf('Das Limit muss zwischen 1 und %d liegen.', self::MAX_KEYWORD_LIMIT));
        }
    }
}
