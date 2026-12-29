<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Market;
use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Kennzahlen der Übersichtsseite: Verläufe aus dem Warehouse und der Bestand der Content-Pipeline.
 * Ein Markt (Sales-Channel) schränkt alle Kennzahlen auf diesen Markt ein, ohne Markt zählt alles.
 */
final class SummaryRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Sichtbarkeitsindex (nur die aktuelle Formel); ohne Markt die Summe über alle Märkte.
     *
     * @return array<string, float>
     */
    public function visibility(string $tenant, ?string $channel, Period $period): array
    {
        return $this->series(
            'SELECT date::text AS d, sum(visibility_score_current) AS v FROM %s.own_visibility_index
             WHERE formula_version = 1 AND visibility_score_current IS NOT NULL AND date BETWEEN ? AND ?%s GROUP BY date ORDER BY date',
            $tenant,
            $channel,
            $period,
        );
    }

    /**
     * @return array<string, float>
     */
    public function clicks(string $tenant, ?string $channel, Period $period): array
    {
        return $this->series(
            'SELECT date::text AS d, sum(clicks) AS v FROM %s.gsc_page_metrics WHERE date BETWEEN ? AND ?%s GROUP BY date ORDER BY date',
            $tenant,
            $channel,
            $period,
        );
    }

    /**
     * Conversions site-weit, alle Goals inklusive Ecommerce.
     *
     * @return array<string, float>
     */
    public function conversions(string $tenant, ?string $channel, Period $period): array
    {
        return $this->series(
            'SELECT date::text AS d, sum(conversions) AS v FROM %s.matomo_goals WHERE date BETWEEN ? AND ?%s GROUP BY date ORDER BY date',
            $tenant,
            $channel,
            $period,
        );
    }

    /**
     * Google-Ads-Kosten und -Conversions.
     *
     * @return array{cost: array<string, float>, conversions: array<string, float>}
     */
    public function paid(string $tenant, ?string $channel, Period $period): array
    {
        $sql = 'SELECT date::text AS d, sum(%s) AS v FROM %%s.google_ads_campaigns WHERE date BETWEEN ? AND ?%%s GROUP BY date ORDER BY date';

        return [
            'cost' => $this->series(\sprintf($sql, 'cost'), $tenant, $channel, $period),
            'conversions' => $this->series(\sprintf($sql, 'conversions'), $tenant, $channel, $period),
        ];
    }

    /**
     * Aktueller Bestand der Aufgaben ohne Papierkorb; mit Markt nur Aufgaben dieses Marktes.
     *
     * @return array{open: int, published: int}
     */
    public function pipeline(string $tenant, ?string $channel): array
    {
        $locale = null === $channel ? null : array_search($channel, Market::CHANNELS, true);
        $row = $this->connection->fetchAssociative(
            \sprintf(
                "SELECT count(*) FILTER (WHERE status <> 'published') AS open, count(*) FILTER (WHERE status = 'published') AS published
                 FROM %s.cf_tasks WHERE deleted_at IS NULL%s",
                Schema::cf($tenant),
                false === $locale || null === $locale ? '' : ' AND locale = ?',
            ),
            false === $locale || null === $locale ? [] : [$locale],
        );

        return ['open' => (int) ($row['open'] ?? 0), 'published' => (int) ($row['published'] ?? 0)];
    }

    /**
     * @param string $sql Abfrage mit zwei Platzhaltern (Schema, Marktfilter) und `date BETWEEN ? AND ?`
     *
     * @return array<string, float>
     */
    private function series(string $sql, string $tenant, ?string $channel, Period $period): array
    {
        $params = $period->bounds();
        if (null !== $channel) {
            $params[] = $channel;
        }
        $out = [];
        foreach ($this->connection->fetchAllAssociative(\sprintf($sql, Schema::dwh($tenant), null === $channel ? '' : ' AND sales_channel = ?'), $params) as $row) {
            $out[(string) $row['d']] = (float) $row['v'];
        }

        return $out;
    }
}
