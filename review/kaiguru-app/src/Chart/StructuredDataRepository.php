<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Seite „Strukturierte Daten“: Abdeckung und Validierung je Seitentyp aus dem
 * Screaming-Frog-Crawl (Tabelle site_pages, Spalten sd_*).
 */
final class StructuredDataRepository
{
    /** Nur indexierbare Seiten mit Status 200 zählen, Weiterleitungen und Fehlerseiten nicht. */
    private const COUNTED = 'status_code = 200 AND indexable AND page_type IS NOT NULL';

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Abdeckung je Seitentyp.
     *
     * @return list<array{page_type: string, pages: int, with_data: int, with_errors: int, with_warnings: int, with_rich_errors: int}>
     */
    public function coverage(string $tenant, string $channel): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT page_type, count(*) AS pages,
                        count(*) FILTER (WHERE sd_types IS NOT NULL) AS with_data,
                        count(*) FILTER (WHERE sd_errors > 0) AS with_errors,
                        count(*) FILTER (WHERE sd_warnings > 0) AS with_warnings,
                        count(*) FILTER (WHERE sd_rich_errors > 0) AS with_rich_errors
                 FROM %s.site_pages
                 WHERE sales_channel = ? AND %s
                 GROUP BY page_type ORDER BY count(*) DESC',
                Schema::dwh($tenant),
                self::COUNTED,
            ),
            [$channel],
        );

        return array_map(static fn (array $r): array => [
            'page_type' => (string) $r['page_type'],
            'pages' => (int) $r['pages'],
            'with_data' => (int) $r['with_data'],
            'with_errors' => (int) $r['with_errors'],
            'with_warnings' => (int) $r['with_warnings'],
            'with_rich_errors' => (int) $r['with_rich_errors'],
        ], $rows);
    }

    /**
     * Wie oft kommt welcher Schema.org-Typ je Seitentyp vor?
     *
     * @return array<string, array<string, int>> Seitentyp => Typ => Seitenzahl
     */
    public function typeUsage(string $tenant, string $channel): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT page_type, trim(t) AS type, count(*) AS pages
                 FROM %s.site_pages, unnest(string_to_array(sd_types, ',')) AS t
                 WHERE sales_channel = ? AND %s AND sd_types IS NOT NULL
                 GROUP BY page_type, trim(t) ORDER BY page_type, count(*) DESC, trim(t)",
                Schema::dwh($tenant),
                self::COUNTED,
            ),
            [$channel],
        );

        $usage = [];
        foreach ($rows as $r) {
            $usage[(string) $r['page_type']][(string) $r['type']] = (int) $r['pages'];
        }

        return $usage;
    }

    /**
     * Seiten mit Validierungsproblemen oder ganz ohne strukturierte Daten.
     *
     * @return list<array{url: string, page_type: string, sd_types: ?string, errors: int, warnings: int, rich_errors: int, rich_warnings: int}>
     */
    public function problems(string $tenant, string $channel, bool $missing, int $limit = 100): array
    {
        $where = $missing ? 'sd_types IS NULL' : '(sd_errors > 0 OR sd_warnings > 0 OR sd_rich_errors > 0 OR sd_rich_warnings > 0)';
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT url, page_type, sd_types, coalesce(sd_errors, 0) AS errors, coalesce(sd_warnings, 0) AS warnings,
                        coalesce(sd_rich_errors, 0) AS rich_errors, coalesce(sd_rich_warnings, 0) AS rich_warnings
                 FROM %s.site_pages
                 WHERE sales_channel = ? AND %s AND %s
                 ORDER BY coalesce(sd_errors, 0) + coalesce(sd_rich_errors, 0) DESC, page_type, url LIMIT %d',
                Schema::dwh($tenant),
                self::COUNTED,
                $where,
                $limit,
            ),
            [$channel],
        );

        return array_map(static fn (array $r): array => [
            'url' => (string) $r['url'],
            'page_type' => (string) $r['page_type'],
            'sd_types' => null === $r['sd_types'] ? null : (string) $r['sd_types'],
            'errors' => (int) $r['errors'],
            'warnings' => (int) $r['warnings'],
            'rich_errors' => (int) $r['rich_errors'],
            'rich_warnings' => (int) $r['rich_warnings'],
        ], $rows);
    }
}
