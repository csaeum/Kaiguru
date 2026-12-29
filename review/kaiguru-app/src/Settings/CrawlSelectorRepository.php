<?php

declare(strict_types=1);

namespace App\Settings;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Crawl-Selektoren (`cf_crawl_selectors`): welchen Bereich der Live-Seite Agent 1 je Inhaltstyp liest.
 * Ohne Eintrag gilt der globale Selektor `main.content-main`.
 */
final class CrawlSelectorRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function all(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT content_type, container_selector, label, created_at FROM %s.cf_crawl_selectors ORDER BY content_type', Schema::cf($tenant)),
        );
    }

    public function save(string $tenant, string $contentType, string $selector, string $label): void
    {
        $this->connection->executeStatement(
            \sprintf(
                'INSERT INTO %s.cf_crawl_selectors (content_type, container_selector, label) VALUES (?, ?, ?)
                 ON CONFLICT (content_type) DO UPDATE SET container_selector = EXCLUDED.container_selector, label = EXCLUDED.label',
                Schema::cf($tenant),
            ),
            [$contentType, $selector, $label],
        );
    }

    public function delete(string $tenant, string $contentType): bool
    {
        return $this->connection->executeStatement(
            \sprintf('DELETE FROM %s.cf_crawl_selectors WHERE content_type = ?', Schema::cf($tenant)),
            [$contentType],
        ) > 0;
    }
}
