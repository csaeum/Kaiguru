<?php

declare(strict_types=1);

namespace App\Catalog;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Produkte und Kategorien aus dem Warehouse samt der Pflegedaten für die Agenten.
 */
final class CatalogRepository
{
    private const EMPTY_PRODUCT_DATA = 'pd.id IS NULL OR (
        coalesce(array_length(pd.image_urls, 1), 0) = 0
        AND coalesce(array_length(pd.pdf_paths, 1), 0) = 0
        AND pd.notes IS NULL AND pd.missing_data_hints IS NULL)';

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Eine Zeile je Produkt, Preis und Bestand stammen aus DE, sonst aus dem ersten Markt.
     *
     * @return list<array<string, mixed>>
     */
    public function products(string $tenant, bool $notEnriched = false): array
    {
        $order = "ORDER BY (p.sales_channel <> 'de'), p.sales_channel";
        $having = $notEnriched ? \sprintf('HAVING count(*) FILTER (WHERE %s) > 0', self::EMPTY_PRODUCT_DATA) : '';

        return array_map($this->decodeChannels(...), $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT p.product_id,
                        (array_agg(p.product_number {$order}))[1] AS product_number,
                        (array_agg(p.name {$order}))[1] AS name,
                        (array_agg(p.price_gross {$order}))[1] AS price_gross,
                        (array_agg(p.stock {$order}))[1] AS stock,
                        (array_agg(p.sales_channel {$order}))[1] AS first_channel,
                        bool_or(p.active) AS active,
                        array_to_json(array_agg(DISTINCT p.sales_channel ORDER BY p.sales_channel)) AS channels,
                        bool_or(coalesce(array_length(pd.image_urls, 1), 0) > 0) AS has_images,
                        bool_or(coalesce(array_length(pd.pdf_paths, 1), 0) > 0) AS has_pdfs,
                        bool_or(pd.missing_data_hints IS NOT NULL) AS has_hints,
                        count(*) FILTER (WHERE %s) AS channels_missing
                 FROM %s.shopware_products p
                 LEFT JOIN %s.cf_product_data pd
                        ON pd.product_id = p.product_id AND pd.sales_channel = p.sales_channel AND pd.tenant = ?
                 WHERE p.product_id IS NOT NULL
                 GROUP BY p.product_id
                 %s
                 ORDER BY name",
                self::EMPTY_PRODUCT_DATA,
                Schema::dwh($tenant),
                Schema::cf($tenant),
                $having,
            ),
            [$tenant],
        ));
    }

    /**
     * @return array<string, mixed>|null
     */
    public function product(string $tenant, string $productId, string $channel): ?array
    {
        $product = $this->connection->fetchAssociative(
            \sprintf(
                'SELECT p.product_id, p.product_number, p.name, p.active, p.sales_channel, p.price_gross, p.stock, p.updated_at,
                        pg.url AS live_url,
                        array_to_json(pd.image_urls) AS image_urls, array_to_json(pd.pdf_paths) AS pdf_paths,
                        pd.notes, pd.missing_data_hints, pd.updated_at AS saved_at
                 FROM %1$s.shopware_products p
                 LEFT JOIN %1$s.shopware_pages pg ON pg.page_product_id = p.product_id AND pg.sales_channel = p.sales_channel
                 LEFT JOIN %2$s.cf_product_data pd
                        ON pd.product_id = p.product_id AND pd.sales_channel = p.sales_channel AND pd.tenant = ?
                 WHERE p.product_id = ? AND p.sales_channel = ?
                 LIMIT 1',
                Schema::dwh($tenant),
                Schema::cf($tenant),
            ),
            [$tenant, $productId, $channel],
        );
        if (false === $product) {
            return null;
        }

        foreach (['image_urls', 'pdf_paths'] as $column) {
            $product[$column] = \is_string($product[$column]) ? json_decode($product[$column], true, 8, \JSON_THROW_ON_ERROR) : [];
        }

        return $product;
    }

    /**
     * @param list<string> $imageUrls
     * @param list<string> $pdfPaths
     */
    public function saveProduct(string $tenant, string $productId, string $channel, array $imageUrls, array $pdfPaths, ?string $notes, ?string $hints): void
    {
        $this->connection->executeStatement(
            \sprintf(
                'INSERT INTO %s.cf_product_data (tenant, product_id, sales_channel, image_urls, pdf_paths, notes, missing_data_hints, updated_at)
                 VALUES (?, ?, ?, ARRAY(SELECT jsonb_array_elements_text(?::jsonb)), ARRAY(SELECT jsonb_array_elements_text(?::jsonb)), ?, ?, clock_timestamp())
                 ON CONFLICT (tenant, product_id, sales_channel) DO UPDATE SET
                     image_urls = EXCLUDED.image_urls, pdf_paths = EXCLUDED.pdf_paths, notes = EXCLUDED.notes,
                     missing_data_hints = EXCLUDED.missing_data_hints, updated_at = clock_timestamp()',
                Schema::cf($tenant),
            ),
            [$tenant, $productId, $channel, json_encode($imageUrls, \JSON_THROW_ON_ERROR), json_encode($pdfPaths, \JSON_THROW_ON_ERROR), $notes, $hints],
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function categories(string $tenant): array
    {
        $order = "ORDER BY (c.sales_channel <> 'de'), c.sales_channel";

        return array_map($this->decodeChannels(...), $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT c.category_id,
                        (array_agg(c.name {$order}))[1] AS name,
                        (array_agg(c.url {$order}))[1] AS url,
                        (array_agg(c.sales_channel {$order}))[1] AS first_channel,
                        bool_or(c.active) AS active,
                        array_to_json(array_agg(DISTINCT c.sales_channel ORDER BY c.sales_channel)) AS channels,
                        count(DISTINCT cu.id) AS competitor_url_count
                 FROM %s.shopware_categories c
                 LEFT JOIN %s.cf_competitor_urls cu
                        ON cu.cms_id = c.category_id AND cu.cms_type = 'shopware_category' AND cu.tenant = ?
                       AND cu.sales_channel IN ('all', c.sales_channel)
                 WHERE c.category_id IS NOT NULL
                 GROUP BY c.category_id
                 ORDER BY name",
                Schema::dwh($tenant),
                Schema::cf($tenant),
            ),
            [$tenant],
        ));
    }

    /**
     * @return array<string, mixed>|null
     */
    public function category(string $tenant, string $categoryId, string $channel): ?array
    {
        $category = $this->connection->fetchAssociative(
            \sprintf(
                'SELECT c.category_id, c.name, c.url, c.active, c.sales_channel, c.updated_at,
                        cd.missing_data_hints, cd.updated_at AS saved_at
                 FROM %s.shopware_categories c
                 LEFT JOIN %s.cf_category_data cd
                        ON cd.category_id = c.category_id AND cd.sales_channel = c.sales_channel AND cd.tenant = ?
                 WHERE c.category_id = ? AND c.sales_channel = ?
                 LIMIT 1',
                Schema::dwh($tenant),
                Schema::cf($tenant),
            ),
            [$tenant, $categoryId, $channel],
        );

        return false === $category ? null : $category;
    }

    public function saveCategory(string $tenant, string $categoryId, string $channel, ?string $hints): void
    {
        $this->connection->executeStatement(
            \sprintf(
                'INSERT INTO %s.cf_category_data (tenant, category_id, sales_channel, missing_data_hints, updated_at)
                 VALUES (?, ?, ?, ?, clock_timestamp())
                 ON CONFLICT (tenant, category_id, sales_channel) DO UPDATE SET
                     missing_data_hints = EXCLUDED.missing_data_hints, updated_at = clock_timestamp()',
                Schema::cf($tenant),
            ),
            [$tenant, $categoryId, $channel, $hints],
        );
    }

    /**
     * Einträge dieses Markts und solche für alle Märkte.
     *
     * @return list<array<string, mixed>>
     */
    public function competitorUrls(string $tenant, string $cmsType, string $cmsId, string $channel): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT id, url, label, sales_channel FROM %s.cf_competitor_urls
                 WHERE tenant = ? AND cms_type = ? AND cms_id = ? AND sales_channel IN ('all', ?)
                 ORDER BY created_at, id",
                Schema::cf($tenant),
            ),
            [$tenant, $cmsType, $cmsId, $channel],
        );
    }

    public function addCompetitorUrl(string $tenant, string $cmsType, string $cmsId, string $url, ?string $label, string $scope): void
    {
        $this->connection->executeStatement(
            \sprintf(
                'INSERT INTO %s.cf_competitor_urls (tenant, cms_type, cms_id, url, label, sales_channel)
                 VALUES (?, ?, ?, ?, ?, ?)
                 ON CONFLICT (tenant, cms_type, cms_id, url, sales_channel) DO UPDATE SET label = EXCLUDED.label',
                Schema::cf($tenant),
            ),
            [$tenant, $cmsType, $cmsId, $url, $label, $scope],
        );
    }

    /**
     * Löscht nur einen Eintrag genau dieser Seite, damit eine fremde ID nichts bewirkt.
     */
    public function deleteCompetitorUrl(string $tenant, string $cmsType, string $cmsId, int $id): void
    {
        $this->connection->executeStatement(
            \sprintf('DELETE FROM %s.cf_competitor_urls WHERE id = ? AND tenant = ? AND cms_type = ? AND cms_id = ?', Schema::cf($tenant)),
            [$id, $tenant, $cmsType, $cmsId],
        );
    }

    /**
     * @param array<string, mixed> $row
     *
     * @return array<string, mixed>
     */
    private function decodeChannels(array $row): array
    {
        $row['channels'] = json_decode((string) $row['channels'], true, 4, \JSON_THROW_ON_ERROR);

        return $row;
    }
}
