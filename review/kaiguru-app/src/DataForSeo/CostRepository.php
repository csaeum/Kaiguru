<?php

declare(strict_types=1);

namespace App\DataForSeo;

use Doctrine\DBAL\Connection;

/**
 * Was DataForSEO bisher gekostet hat, aus `shared.dataforseo_api_costs`.
 *
 * Die Beträge stammen 1:1 aus den Antworten von DataForSEO. Der Kurs ist der EZB-Tageskurs zum
 * Zeitpunkt des Aufrufs und wird nie nachträglich neu gerechnet.
 */
final class CostRepository
{
    /** Zeiträume in Tagen, die die Seite anbietet. */
    public const PERIODS = [7, 30, 90, 365];

    /** Klartext je Abfrage-Typ. Ein unbekannter Typ wird mit seinem technischen Namen angezeigt. */
    public const CALL_TYPE_LABELS = [
        'keyword_ranking' => 'Keyword-Ranking (eigene Domains)',
        'keyword_ranking_potential' => 'Keyword-Ranking Potenzial (eigene Domains)',
        'competitor_keywords' => 'Konkurrenz-Keywords',
        'competitor_keywords_potential' => 'Konkurrenz-Keywords Potenzial',
        'competitor_etv' => 'Konkurrenz-ETV',
        'competitor_discovery' => 'Konkurrenten-Erkennung',
        'etv_backfill' => 'ETV-Nachfüllung (historisch)',
        'own_visibility_index' => 'Sichtbarkeitsindex (ETV)',
        'ai_visibility' => 'KI-Sichtbarkeit',
        'serp_check' => 'Live-SERP-Check (Konkurrenzanalyse)',
        'domain_keywords' => 'Domain-Keywords (Konkurrenzanalyse)',
        'backlinks_summary' => 'Backlink-Profil (monatlich)',
        'backlinks_lost' => 'Verlorene Backlinks (monatlich)',
        'backlinks_timeseries' => 'Backlink-Verlauf neu/verloren (monatlich)',
        'keyword_ideas' => 'Keyword-Ideen (monatlich)',
        'search_intent' => 'Suchintention',
    ];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Je Tag (Berliner Zeit) die Abfrage-Typen mit Summen, neueste Tage zuerst, dazu die Tagessumme.
     *
     * @return list<array{date: string, rows: list<array{call_type: string, label: string, calls: int, usd: float, rate: float, eur: float, estimated: bool}>, usd: float, eur: float}>
     */
    public function byDay(string $tenant, int $days): array
    {
        $rows = $this->connection->fetchAllAssociative(
            "SELECT (called_at AT TIME ZONE 'Europe/Berlin')::date AS call_date,
                    call_type,
                    sum(cost_usd) AS cost_usd,
                    sum(cost_eur) AS cost_eur,
                    avg(eur_rate) AS eur_rate,
                    count(*) AS call_count,
                    bool_or(eur_rate_estimated) AS estimated
             FROM shared.dataforseo_api_costs
             WHERE tenant_slug = ? AND called_at >= now() - make_interval(days => ?)
             GROUP BY call_date, call_type
             ORDER BY call_date DESC, call_type",
            [$tenant, $days],
        );

        $grouped = [];
        foreach ($rows as $row) {
            $date = (string) $row['call_date'];
            $type = (string) $row['call_type'];
            $grouped[$date] ??= ['date' => $date, 'rows' => [], 'usd' => 0.0, 'eur' => 0.0];
            $grouped[$date]['rows'][] = [
                'call_type' => $type,
                'label' => self::CALL_TYPE_LABELS[$type] ?? $type,
                'calls' => (int) $row['call_count'],
                'usd' => (float) $row['cost_usd'],
                'rate' => (float) $row['eur_rate'],
                'eur' => (float) $row['cost_eur'],
                'estimated' => (bool) $row['estimated'],
            ];
            $grouped[$date]['usd'] += (float) $row['cost_usd'];
            $grouped[$date]['eur'] += (float) $row['cost_eur'];
        }

        return array_values($grouped);
    }
}
