<?php

declare(strict_types=1);

namespace App\Tenant;

use Doctrine\DBAL\Connection;

/**
 * Lesezugriff auf die Mandanten-Registry in shared.tenants.
 */
final class TenantRegistry
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<string>
     */
    public function activeSlugs(): array
    {
        return array_map(
            strval(...),
            $this->connection->fetchFirstColumn('SELECT slug FROM shared.tenants WHERE active ORDER BY slug'),
        );
    }

    /**
     * @return list<array{slug: string, display_name: string, active: bool, created_at: string}>
     */
    public function all(): array
    {
        /** @var list<array{slug: string, display_name: string, active: bool, created_at: string}> $rows */
        $rows = $this->connection->fetchAllAssociative('SELECT slug, display_name, active, created_at FROM shared.tenants ORDER BY slug');

        return $rows;
    }

    /**
     * @return array{slug: string, display_name: string, active: bool, created_at: string}|null
     */
    public function find(string $slug): ?array
    {
        /** @var array{slug: string, display_name: string, active: bool, created_at: string}|false $row */
        $row = $this->connection->fetchAssociative('SELECT slug, display_name, active, created_at FROM shared.tenants WHERE slug = ?', [$slug]);

        return false === $row ? null : $row;
    }

    /**
     * Zuordnung Markt zu Shopware-Sprache. Leer, solange das Schema des Mandanten fehlt.
     *
     * @return list<array{locale: string, sw_language_id: string|null, label: string|null}>
     */
    public function localeMap(string $slug): array
    {
        if (1 !== preg_match('/^[a-z_][a-z0-9_]*$/', $slug) || [] === $this->connection->fetchFirstColumn('SELECT 1 FROM information_schema.schemata WHERE schema_name = ?', [$slug.'_cf'])) {
            return [];
        }

        /** @var list<array{locale: string, sw_language_id: string|null, label: string|null}> $rows */
        $rows = $this->connection->fetchAllAssociative(\sprintf('SELECT locale, sw_language_id, label FROM %s_cf.cf_locale_map ORDER BY locale', $slug));

        return $rows;
    }

    /**
     * @throws \Doctrine\DBAL\Exception\UniqueConstraintViolationException wenn der Slug schon vergeben ist
     */
    public function create(string $slug, string $displayName): void
    {
        $this->connection->executeStatement('INSERT INTO shared.tenants (slug, display_name) VALUES (?, ?)', [$slug, $displayName]);
    }

    /**
     * Nur für den Rückbau, wenn das Anlegen der Schemas nach dem Registry-Eintrag scheitert.
     * Löscht die Zugangsdaten des Mandanten mit (ON DELETE CASCADE).
     */
    public function delete(string $slug): void
    {
        $this->connection->executeStatement('DELETE FROM shared.tenants WHERE slug = ?', [$slug]);
    }
}
