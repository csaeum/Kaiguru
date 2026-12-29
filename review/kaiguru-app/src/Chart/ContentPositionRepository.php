<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Rohdaten der Seite „Content-Hierarchie“: die Messwerte des neuesten Messtags aus
 * site_content_positions (monatlich per Screaming Frog gemessen, je Markt und Viewport).
 */
final class ContentPositionRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Alle Messwerte des neuesten Messtags eines Marktes für einen Viewport.
     *
     * @return array{measured_on: ?string, rows: list<array{url: string, page_type: string, element: string, y: ?int, page_height: ?int, viewport_height: ?int}>}
     */
    public function latest(string $tenant, string $channel, string $viewport): array
    {
        $schema = Schema::dwh($tenant);
        $date = $this->connection->fetchOne(
            \sprintf('SELECT max(measured_on)::text FROM %s.site_content_positions WHERE sales_channel = ? AND viewport = ?', $schema),
            [$channel, $viewport],
        );
        if (!\is_string($date)) {
            return ['measured_on' => null, 'rows' => []];
        }

        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT url, page_type, element, y_position, page_height, viewport_height
                 FROM %s.site_content_positions
                 WHERE sales_channel = ? AND viewport = ? AND measured_on = ?
                 ORDER BY page_type, url, element',
                $schema,
            ),
            [$channel, $viewport, $date],
        );

        return [
            'measured_on' => $date,
            'rows' => array_map(static fn (array $r): array => [
                'url' => (string) $r['url'],
                'page_type' => (string) $r['page_type'],
                'element' => (string) $r['element'],
                'y' => null === $r['y_position'] ? null : (int) $r['y_position'],
                'page_height' => null === $r['page_height'] ? null : (int) $r['page_height'],
                'viewport_height' => null === $r['viewport_height'] ? null : (int) $r['viewport_height'],
            ], $rows),
        ];
    }
}
