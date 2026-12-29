<?php

declare(strict_types=1);

namespace App\Ads;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Google-Ads-Listen aus den wöchentlich befüllten Tabellen `google_ads_campaigns`,
 * `google_ads_keywords` und `google_ads_paid_organic_overlap`. Nur Lesen, kein Aufruf der Google-Ads-API.
 */
final class AdsListRepository
{
    /** Zeiträume in Tagen, die die Seiten anbieten. */
    public const PERIODS = [7, 30, 90];

    /** So viele Keywords zeigt die Keyword-Liste höchstens, die teuersten zuerst. */
    public const KEYWORD_LIMIT = 500;

    /** Klartext je Signal aus der Paid/Organik-Gegenüberstellung. */
    public const SIGNAL_LABELS = [
        'ranke_organisch_gut' => 'Rankt organisch gut',
        'organische_luecke' => 'Organische Lücke',
        'grenzbereich' => 'Grenzbereich',
    ];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Eine Zeile je Kampagne: Stammdaten aus dem neuesten Datensatz im Zeitraum, Kennzahlen summiert.
     * CPA und ROAS sind leer, wenn es keine Conversions bzw. keine Kosten gibt.
     *
     * @return list<array{campaign_id: string, sales_channel: string, name: string, status: string, type: ?string, impressions: int, clicks: int, cost: float, conversions: float, conversions_value: float, cpa: ?float, roas: ?float}>
     */
    public function campaigns(string $tenant, int $days, ?string $market): array
    {
        $table = Schema::dwh($tenant).'.google_ads_campaigns';
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'WITH agg AS (
                     SELECT campaign_id, sum(impressions) AS impressions, sum(clicks) AS clicks, sum(cost) AS cost,
                            sum(conversions) AS conversions, sum(conversions_value) AS conversions_value
                     FROM %1$s WHERE date >= CURRENT_DATE - ?::int GROUP BY campaign_id
                 ), latest AS (
                     SELECT DISTINCT ON (campaign_id) campaign_id, sales_channel, campaign_name, status, channel_type
                     FROM %1$s WHERE date >= CURRENT_DATE - ?::int ORDER BY campaign_id, date DESC
                 )
                 SELECT l.campaign_id, l.sales_channel, l.campaign_name, l.status, l.channel_type,
                        a.impressions, a.clicks, a.cost, a.conversions, a.conversions_value
                 FROM agg a JOIN latest l ON l.campaign_id = a.campaign_id
                 WHERE (?::text IS NULL OR l.sales_channel = ?)
                 ORDER BY a.cost DESC NULLS LAST',
                $table,
            ),
            [$days, $days, $market, $market],
        );

        return array_map(static function (array $r): array {
            $cost = (float) $r['cost'];
            $conversions = (float) $r['conversions'];
            $value = (float) $r['conversions_value'];

            return [
                'campaign_id' => (string) $r['campaign_id'],
                'sales_channel' => (string) $r['sales_channel'],
                'name' => (string) $r['campaign_name'],
                'status' => (string) $r['status'],
                'type' => null === $r['channel_type'] ? null : (string) $r['channel_type'],
                'impressions' => (int) $r['impressions'],
                'clicks' => (int) $r['clicks'],
                'cost' => $cost,
                'conversions' => $conversions,
                'conversions_value' => $value,
                'cpa' => $conversions > 0 ? $cost / $conversions : null,
                'roas' => $cost > 0 ? $value / $cost : null,
            ];
        }, $rows);
    }

    /**
     * Keyword-Leistung im Zeitraum mit dem Paid/Organik-Signal (das Signal rechnet immer mit den
     * letzten 30 Tagen, unabhängig vom gewählten Zeitraum). Die teuersten KEYWORD_LIMIT Zeilen.
     *
     * @return list<array{keyword: string, sales_channel: string, campaign: ?string, match_type: ?string, impressions: int, clicks: int, cost: float, conversions: float, quality_score: ?int, organic_position: ?float, organic_url: ?string, signal: ?string}>
     */
    public function keywords(string $tenant, int $days, ?string $market): array
    {
        $dwh = Schema::dwh($tenant);
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'WITH agg AS (
                     SELECT sales_channel, campaign_id, ad_group_id, criterion_id,
                            max(keyword_text) AS keyword_text, max(match_type) AS match_type,
                            sum(impressions) AS impressions, sum(clicks) AS clicks, sum(cost) AS cost,
                            sum(conversions) AS conversions, max(quality_score) AS quality_score
                     FROM %1$s.google_ads_keywords WHERE date >= CURRENT_DATE - ?::int
                     GROUP BY sales_channel, campaign_id, ad_group_id, criterion_id
                 )
                 SELECT a.*, g.campaign_name, o.organic_position, o.organic_url, o.signal
                 FROM agg a
                 LEFT JOIN %1$s.google_ads_campaign_geo g ON g.campaign_id = a.campaign_id
                 LEFT JOIN %1$s.google_ads_paid_organic_overlap o
                        ON o.sales_channel = a.sales_channel AND lower(o.keyword_text) = lower(a.keyword_text)
                 WHERE (?::text IS NULL OR a.sales_channel = ?)
                 ORDER BY a.cost DESC NULLS LAST
                 LIMIT %2$d',
                $dwh,
                self::KEYWORD_LIMIT,
            ),
            [$days, $market, $market],
        );

        return array_map(static fn (array $r): array => [
            'keyword' => (string) $r['keyword_text'],
            'sales_channel' => (string) $r['sales_channel'],
            'campaign' => null === $r['campaign_name'] ? null : (string) $r['campaign_name'],
            'match_type' => null === $r['match_type'] ? null : (string) $r['match_type'],
            'impressions' => (int) $r['impressions'],
            'clicks' => (int) $r['clicks'],
            'cost' => (float) $r['cost'],
            'conversions' => (float) $r['conversions'],
            'quality_score' => null === $r['quality_score'] ? null : (int) $r['quality_score'],
            'organic_position' => null === $r['organic_position'] ? null : (float) $r['organic_position'],
            'organic_url' => null === $r['organic_url'] ? null : (string) $r['organic_url'],
            'signal' => null === $r['signal'] ? null : (string) $r['signal'],
        ], $rows);
    }

    /**
     * @return list<array{sales_channel: string, keyword: string, paid_cost: float, paid_clicks: int, organic_position: ?float, organic_url: ?string, signal: ?string}>
     */
    public function overlap(string $tenant, ?string $market): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT sales_channel, keyword_text, paid_cost_30d, paid_clicks_30d, organic_position, organic_url, signal
                 FROM %s.google_ads_paid_organic_overlap
                 WHERE (?::text IS NULL OR sales_channel = ?)
                 ORDER BY paid_cost_30d DESC NULLS LAST',
                Schema::dwh($tenant),
            ),
            [$market, $market],
        );

        return array_map(static fn (array $r): array => [
            'sales_channel' => (string) $r['sales_channel'],
            'keyword' => (string) $r['keyword_text'],
            'paid_cost' => (float) $r['paid_cost_30d'],
            'paid_clicks' => (int) $r['paid_clicks_30d'],
            'organic_position' => null === $r['organic_position'] ? null : (float) $r['organic_position'],
            'organic_url' => null === $r['organic_url'] ? null : (string) $r['organic_url'],
            'signal' => null === $r['signal'] ? null : (string) $r['signal'],
        ], $rows);
    }
}
