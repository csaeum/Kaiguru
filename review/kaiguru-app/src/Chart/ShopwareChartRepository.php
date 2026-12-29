<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Shopware-Seite: Verkaufskennzahlen je Markt aus dem Produkt-Import.
 */
final class ShopwareChartRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Aktueller Stand je Markt über alle aktiven Produktseiten. Der Import überschreibt die Zeilen
     * (kein Datum), es gibt deshalb nur den Momentstand und keinen Verlauf.
     *
     * @return list<array{channel: string, products: int, orders: int, revenue: float, quantity: int}>
     */
    public function salesByChannel(string $tenant, ?string $channel = null): array
    {
        $rows = $this->connection->fetchAllAssociative(\sprintf(
            'SELECT sales_channel, count(*) AS products, coalesce(sum(orders), 0) AS orders, coalesce(sum(revenue_gross), 0) AS revenue, coalesce(sum(quantity_sold), 0) AS quantity
             FROM %s.shopware_pages WHERE active = true%s GROUP BY sales_channel ORDER BY sales_channel',
            Schema::dwh($tenant),
            null === $channel ? '' : ' AND sales_channel = ?',
        ), null === $channel ? [] : [$channel]);

        return array_map(static fn (array $r): array => [
            'channel' => (string) $r['sales_channel'],
            'products' => (int) $r['products'],
            'orders' => (int) $r['orders'],
            'revenue' => (float) $r['revenue'],
            'quantity' => (int) $r['quantity'],
        ], $rows);
    }
}
