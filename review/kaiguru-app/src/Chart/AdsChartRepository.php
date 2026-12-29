<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Google-Ads-Seite: Kosten, Klicks, Conversions und CPA sowie Top-Kampagnen und -Keywords.
 */
final class AdsChartRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Kosten je Markt und Tag.
     *
     * @return array<string, array<string, float>> Markt => Tag => Kosten
     */
    public function costByChannel(string $tenant, Period $period): array
    {
        $out = [];
        foreach ($this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, sales_channel AS ch, sum(cost) AS v FROM %s.google_ads_campaigns
                 WHERE date BETWEEN ? AND ? GROUP BY date, sales_channel ORDER BY date',
                Schema::dwh($tenant),
            ),
            $period->bounds(),
        ) as $r) {
            $out[(string) $r['ch']][(string) $r['d']] = (float) $r['v'];
        }

        return $out;
    }

    /**
     * Tageswerte eines Marktes. Der CPA ist leer an Tagen ohne Conversion.
     *
     * @return list<array{d: string, clicks: float, conversions: float, cpa: ?float}>
     */
    public function daily(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, sum(clicks) AS clicks, sum(conversions) AS conversions, sum(cost) / NULLIF(sum(conversions), 0) AS cpa
                 FROM %s.google_ads_campaigns
                 WHERE sales_channel = ? AND date BETWEEN ? AND ? GROUP BY date ORDER BY date',
                Schema::dwh($tenant),
            ),
            [$channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'], 'clicks' => (float) $r['clicks'], 'conversions' => (float) $r['conversions'],
            'cpa' => null === $r['cpa'] ? null : (float) $r['cpa'],
        ], $rows);
    }

    /**
     * @return list<array{name: string, channel: string, status: string, cost: float, clicks: int, conversions: float, cpa: ?float}>
     */
    public function topCampaigns(string $tenant, Period $period, int $limit = 10): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT campaign_name, sales_channel, status, sum(cost) AS cost, sum(clicks) AS clicks, sum(conversions) AS conversions,
                        sum(cost) / NULLIF(sum(conversions), 0) AS cpa
                 FROM %s.google_ads_campaigns WHERE date BETWEEN ? AND ?
                 GROUP BY campaign_name, sales_channel, status ORDER BY sum(cost) DESC LIMIT %d',
                Schema::dwh($tenant),
                $limit,
            ),
            $period->bounds(),
        );

        return array_map(static fn (array $r): array => [
            'name' => (string) $r['campaign_name'], 'channel' => (string) $r['sales_channel'], 'status' => (string) $r['status'],
            'cost' => (float) $r['cost'], 'clicks' => (int) $r['clicks'], 'conversions' => (float) $r['conversions'],
            'cpa' => null === $r['cpa'] ? null : (float) $r['cpa'],
        ], $rows);
    }

    /**
     * Top-Keywords nach Kosten, mit dem Überschneidungs-Signal aus bezahlter und organischer Platzierung.
     *
     * @return list<array{keyword: string, channel: string, cost: float, clicks: int, conversions: float, signal: ?string}>
     */
    public function topKeywords(string $tenant, Period $period, int $limit = 10): array
    {
        $schema = Schema::dwh($tenant);
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT k.keyword_text, k.sales_channel, sum(k.cost) AS cost, sum(k.clicks) AS clicks, sum(k.conversions) AS conversions, o.signal
                 FROM %1$s.google_ads_keywords k
                 LEFT JOIN %1$s.google_ads_paid_organic_overlap o ON o.sales_channel = k.sales_channel AND lower(o.keyword_text) = lower(k.keyword_text)
                 WHERE k.date BETWEEN ? AND ?
                 GROUP BY k.keyword_text, k.sales_channel, o.signal ORDER BY sum(k.cost) DESC LIMIT %2$d',
                $schema,
                $limit,
            ),
            $period->bounds(),
        );

        return array_map(static fn (array $r): array => [
            'keyword' => (string) $r['keyword_text'], 'channel' => (string) $r['sales_channel'], 'cost' => (float) $r['cost'],
            'clicks' => (int) $r['clicks'], 'conversions' => (float) $r['conversions'], 'signal' => null === $r['signal'] ? null : (string) $r['signal'],
        ], $rows);
    }
}
