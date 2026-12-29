<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Matomo-Seite: Besuche, KI-Sichtbarkeit und Conversions je Markt.
 */
final class MatomoChartRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array{d: string, visits: float, unique: float, bounce: float, actions: float}>
     */
    public function visits(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->rows(
            'SELECT date::text AS d, nb_visits, nb_uniq_visitors, bounce_rate, actions_per_visit FROM %s.matomo_visits
             WHERE sales_channel = ? AND date BETWEEN ? AND ? ORDER BY date',
            $tenant,
            $channel,
            $period,
        );

        return array_map(static fn (array $r): array => [
            'd' => (string) $r['d'], 'visits' => (float) $r['nb_visits'], 'unique' => (float) $r['nb_uniq_visitors'],
            'bounce' => (float) $r['bounce_rate'], 'actions' => (float) $r['actions_per_visit'],
        ], $rows);
    }

    /**
     * Besuche über KI-Assistenten, je Assistent und Tag.
     *
     * @return array<string, array<string, float>> Assistent => Tag => Besuche
     */
    public function aiReferrals(string $tenant, string $channel, Period $period): array
    {
        $out = [];
        foreach ($this->rows(
            'SELECT date::text AS d, assistant_name AS name, sum(nb_visits) AS v FROM %s.matomo_ai_referrals
             WHERE sales_channel = ? AND date BETWEEN ? AND ? GROUP BY date, assistant_name ORDER BY date',
            $tenant,
            $channel,
            $period,
        ) as $r) {
            $out[(string) $r['name']][(string) $r['d']] = (float) $r['v'];
        }

        return $out;
    }

    /**
     * @return list<array{d: string, human: float, agent: float}>
     */
    public function humanVsAgent(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->rows(
            'SELECT date::text AS d, nb_visits_human, nb_visits_ai_agent FROM %s.matomo_ai_agents_overview
             WHERE sales_channel = ? AND date BETWEEN ? AND ? ORDER BY date',
            $tenant,
            $channel,
            $period,
        );

        return array_map(static fn (array $r): array => ['d' => (string) $r['d'], 'human' => (float) $r['nb_visits_human'], 'agent' => (float) $r['nb_visits_ai_agent']], $rows);
    }

    /**
     * Zitier-Anteil (0 bis 1) je Tag.
     *
     * @return array<string, float>
     */
    public function aiVisibility(string $tenant, string $channel, Period $period): array
    {
        $out = [];
        foreach ($this->rows(
            'SELECT date::text AS d, ai_visibility_score AS v FROM %s.ai_visibility_index
             WHERE sales_channel = ? AND ai_visibility_score IS NOT NULL AND date BETWEEN ? AND ? ORDER BY date',
            $tenant,
            $channel,
            $period,
        ) as $r) {
            $out[(string) $r['d']] = (float) $r['v'];
        }

        return $out;
    }

    /**
     * @return list<array{chatbot: string, url: string, requests: int}>
     */
    public function chatbotPages(string $tenant, string $channel, Period $period, int $limit = 50): array
    {
        $rows = $this->rows(
            \sprintf(
                'SELECT chatbot_name, page_url, sum(requests) AS total FROM %%s.matomo_ai_chatbot_requests
                 WHERE sales_channel = ? AND date BETWEEN ? AND ?
                 GROUP BY chatbot_name, page_url ORDER BY total DESC LIMIT %d',
                $limit,
            ),
            $tenant,
            $channel,
            $period,
        );

        return array_map(static fn (array $r): array => ['chatbot' => (string) $r['chatbot_name'], 'url' => (string) $r['page_url'], 'requests' => (int) $r['total']], $rows);
    }

    /**
     * Conversions und Umsatz site-weit, alle Goals zusammen.
     *
     * @return list<array{d: string, conversions: float, revenue: float}>
     */
    public function goals(string $tenant, string $channel, Period $period): array
    {
        $rows = $this->rows(
            'SELECT date::text AS d, sum(conversions) AS c, sum(revenue) AS r FROM %s.matomo_goals
             WHERE sales_channel = ? AND date BETWEEN ? AND ? GROUP BY date ORDER BY date',
            $tenant,
            $channel,
            $period,
        );

        return array_map(static fn (array $r): array => ['d' => (string) $r['d'], 'conversions' => (float) $r['c'], 'revenue' => (float) $r['r']], $rows);
    }

    /**
     * Seitengenaue Conversions, nur für URLs, zu denen Matomo Werte liefert.
     *
     * @return list<array{url: string, goal: string, conversions: int, revenue: float}>
     */
    public function pageConversions(string $tenant, string $channel, Period $period, int $limit = 50): array
    {
        $rows = $this->rows(
            \sprintf(
                'SELECT url, goal_id, sum(conversions) AS c, sum(revenue) AS r FROM %%s.matomo_page_conversions
                 WHERE sales_channel = ? AND date BETWEEN ? AND ?
                 GROUP BY url, goal_id ORDER BY c DESC, r DESC LIMIT %d',
                $limit,
            ),
            $tenant,
            $channel,
            $period,
        );

        return array_map(static fn (array $r): array => ['url' => (string) $r['url'], 'goal' => (string) $r['goal_id'], 'conversions' => (int) $r['c'], 'revenue' => (float) $r['r']], $rows);
    }

    /**
     * @return list<array<string, mixed>>
     */
    private function rows(string $sql, string $tenant, string $channel, Period $period): array
    {
        return $this->connection->fetchAllAssociative(\sprintf($sql, Schema::dwh($tenant)), [$channel, ...$period->bounds()]);
    }
}
