<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Seite „Search Console: KI“ (Issue #215): Tagesverlauf und Top-Seiten der Google-KI-Daten
 * (`gsc_ai_page_metrics`, scope=generativeAi), jeweils neben den Web-Zahlen (`gsc_page_metrics`).
 * Beide Tabellen werden je Seite summiert, die Ebene ist also dieselbe.
 */
final class SearchConsoleAiRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Web und KI je Tag. Ein Wert ist `null`, wenn es an dem Tag keine Zeile gibt (nicht „0“):
     * Vor dem 2026-05-18 gibt es keine KI-Daten, das soll im Diagramm als Lücke erscheinen.
     *
     * @return list<array{d: string, web_clicks: ?float, web_impressions: ?float, ai_clicks: ?float, ai_impressions: ?float}>
     */
    public function daily(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT date::text AS d, w.clicks AS web_clicks, w.impressions AS web_impressions, a.clicks AS ai_clicks, a.impressions AS ai_impressions
                 FROM (SELECT date, sum(clicks) AS clicks, sum(impressions) AS impressions
                       FROM %1$s.gsc_page_metrics WHERE sales_channel = ? AND date BETWEEN ? AND ? GROUP BY date) w
                 FULL JOIN (SELECT date, sum(clicks) AS clicks, sum(impressions) AS impressions
                            FROM %1$s.gsc_ai_page_metrics WHERE sales_channel = ? AND date BETWEEN ? AND ? GROUP BY date) a USING (date)
                 ORDER BY date',
                Schema::dwh($tenant),
            ),
            [$channel, ...$period->bounds(), $channel, ...$period->bounds()],
        );

        $number = static fn (mixed $value): ?float => null === $value ? null : (float) $value;

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'],
            'web_clicks' => $number($r['web_clicks']),
            'web_impressions' => $number($r['web_impressions']),
            'ai_clicks' => $number($r['ai_clicks']),
            'ai_impressions' => $number($r['ai_impressions']),
        ], $rows);
    }

    /**
     * Seiten mit den meisten KI-Impressionen, dazu die Web-Impressionen derselben Seite im selben Zeitraum
     * (`null`, wenn die Seite dort keine Zeile hat).
     *
     * @return list<array{url: string, clicks: int, impressions: int, web_impressions: ?int}>
     */
    public function topPages(string $tenant, string $channel, Period $period, int $limit = 50): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'WITH ai AS (
                     SELECT url, sum(clicks) AS clicks, sum(impressions) AS impressions
                     FROM %1$s.gsc_ai_page_metrics
                     WHERE sales_channel = ? AND date BETWEEN ? AND ?
                     GROUP BY url ORDER BY sum(impressions) DESC, sum(clicks) DESC, url LIMIT %2$d
                 )
                 SELECT ai.url, ai.clicks, ai.impressions,
                        (SELECT sum(w.impressions) FROM %1$s.gsc_page_metrics w
                         WHERE w.sales_channel = ? AND w.date BETWEEN ? AND ? AND w.url = ai.url) AS web_impressions
                 FROM ai ORDER BY ai.impressions DESC, ai.clicks DESC, ai.url',
                Schema::dwh($tenant),
                $limit,
            ),
            [$channel, ...$period->bounds(), $channel, ...$period->bounds()],
        );

        return array_map(static fn (array $r): array => [
            'url' => (string) $r['url'],
            'clicks' => (int) $r['clicks'],
            'impressions' => (int) $r['impressions'],
            'web_impressions' => null === $r['web_impressions'] ? null : (int) $r['web_impressions'],
        ], $rows);
    }
}
