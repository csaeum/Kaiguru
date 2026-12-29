<?php

declare(strict_types=1);

namespace App\Opportunity;

use App\Tenant\Schema;
use Doctrine\DBAL\ArrayParameterType;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;

/**
 * Lesen und Ignorieren von SEO-Opportunities. Offene Einträge werden je Seite und Markt gebündelt.
 */
final class OpportunityRepository
{
    private const COOLDOWN_DAYS = 45;

    public function __construct(private readonly Connection $connection)
    {
    }

    public function countGrouped(string $tenant, ?string $type, ?string $locale, ?string $group = null): int
    {
        [$where, $params] = $this->filter($tenant, $type, $locale, 'new', $group);

        return (int) $this->connection->fetchOne(
            \sprintf('SELECT count(DISTINCT (locale, url)) FROM %s.cf_seo_opportunities WHERE %s', Schema::cf($tenant), $where),
            $params,
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function listGrouped(string $tenant, ?string $type, ?string $locale, int $limit, int $offset, ?string $group = null): array
    {
        $cf = Schema::cf($tenant);
        [$where, $params] = $this->filter($tenant, $type, $locale, 'new', $group);
        $match = 't.deleted_at IS NULL AND t.locale = g.locale AND ((g.cms_id IS NOT NULL AND t.cms_id = g.cms_id) OR t.url = g.url)';
        $days = self::COOLDOWN_DAYS;

        $rows = $this->connection->fetchAllAssociative(
            <<<SQL
                WITH grp AS (
                    SELECT
                        locale,
                        url,
                        MAX(cms_id) AS cms_id,
                        array_to_json(array_agg(id ORDER BY id)) AS opp_ids,
                        array_to_json(array_agg(DISTINCT opportunity_type ORDER BY opportunity_type)) AS opportunity_types,
                        MAX(impressions) AS impressions,
                        MIN(avg_position) FILTER (WHERE avg_position IS NOT NULL) AS avg_position,
                        MAX(ctr) AS ctr,
                        (array_agg(priority ORDER BY CASE priority
                            WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 9 END))[1] AS priority,
                        MAX(priority_score) AS priority_score,
                        (array_agg(keyword ORDER BY avg_position ASC NULLS LAST))[1] AS keyword
                    FROM {$cf}.cf_seo_opportunities
                    WHERE {$where}
                    GROUP BY locale, url
                )
                SELECT
                    g.*,
                    active.id AS active_task_id,
                    active.status AS active_task_status,
                    (SELECT (t.updated_at + INTERVAL '{$days} days')::date
                     FROM {$cf}.cf_tasks t
                     WHERE t.status = 'published' AND {$match}
                     ORDER BY t.updated_at DESC
                     LIMIT 1) AS cooldown_until
                FROM grp g
                LEFT JOIN LATERAL (
                    SELECT t.id, t.status
                    FROM {$cf}.cf_tasks t
                    WHERE t.status NOT IN ('published', 'publish_failed') AND {$match}
                    ORDER BY t.updated_at DESC
                    LIMIT 1
                ) active ON true
                ORDER BY g.priority_score DESC NULLS LAST,
                         CASE g.priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 9 END,
                         g.impressions DESC NULLS LAST, g.avg_position ASC NULLS LAST, g.locale, g.url
                LIMIT :row_limit OFFSET :row_offset
                SQL,
            $params + ['row_limit' => $limit, 'row_offset' => $offset],
            ['row_limit' => ParameterType::INTEGER, 'row_offset' => ParameterType::INTEGER],
        );

        return array_map(static function (array $row): array {
            $row['opp_ids'] = json_decode((string) $row['opp_ids'], true, 2, \JSON_THROW_ON_ERROR);
            $row['opportunity_types'] = json_decode((string) $row['opportunity_types'], true, 2, \JSON_THROW_ON_ERROR);

            return $row;
        }, $rows);
    }

    /**
     * Alle offenen Opportunities derselben Seite und desselben Markts wie die angegebene.
     * Null, wenn sie nicht existiert oder die Gruppe nicht mehr offen ist.
     *
     * @return array{locale: string, url: string, cms_id: mixed, opp_ids: list<int>, opportunity_types: list<string>, opportunities: list<array<string, mixed>>, priority: mixed, priority_score: mixed, active_task_id: mixed, active_task_status: mixed, cooldown_until: mixed}|null
     */
    public function group(string $tenant, int $id, ?string $group = null): ?array
    {
        $cf = Schema::cf($tenant);
        $origin = $this->connection->fetchAssociative(
            "SELECT locale, url FROM {$cf}.cf_seo_opportunities WHERE id = ? AND tenant = ?",
            [$id, $tenant],
        );
        if (false === $origin) {
            return null;
        }

        $locale = (string) $origin['locale'];
        $url = (string) $origin['url'];
        $items = $this->connection->fetchAllAssociative(
            "SELECT id, opportunity_type, keyword, avg_position, impressions, ctr, priority, priority_score, optimization_goal, cms_id
             FROM {$cf}.cf_seo_opportunities
             WHERE tenant = ? AND url = ? AND locale = ? AND status = 'new'{$this->typeClause($group)}
             ORDER BY opportunity_type, id",
            [$tenant, $url, $locale],
        );
        if ([] === $items) {
            return null;
        }

        $cmsId = array_values(array_filter(array_column($items, 'cms_id')))[0] ?? null;
        $match = 't.deleted_at IS NULL AND t.locale = :locale AND ((CAST(:cms_id AS text) IS NOT NULL AND t.cms_id = :cms_id) OR t.url = :url)';
        $params = ['locale' => $locale, 'cms_id' => $cmsId, 'url' => $url];
        $active = $this->connection->fetchAssociative(
            "SELECT t.id, t.status FROM {$cf}.cf_tasks t
             WHERE t.status NOT IN ('published', 'publish_failed') AND {$match}
             ORDER BY t.updated_at DESC NULLS LAST LIMIT 1",
            $params,
        );
        $days = self::COOLDOWN_DAYS;
        $cooldown = $this->connection->fetchOne(
            "SELECT (t.updated_at + INTERVAL '{$days} days')::date FROM {$cf}.cf_tasks t
             WHERE t.status = 'published' AND {$match}
             ORDER BY t.updated_at DESC NULLS LAST LIMIT 1",
            $params,
        );

        $ranked = array_filter(array_column($items, 'priority'));
        usort($ranked, static fn (mixed $a, mixed $b): int => (['high' => 1, 'medium' => 2, 'low' => 3][$a] ?? 9) <=> (['high' => 1, 'medium' => 2, 'low' => 3][$b] ?? 9));
        $scores = array_filter(array_column($items, 'priority_score'), static fn (mixed $score): bool => null !== $score);

        return [
            'locale' => $locale,
            'url' => $url,
            'cms_id' => $cmsId,
            'opp_ids' => array_map(intval(...), array_column($items, 'id')),
            'opportunity_types' => array_values(array_unique(array_map(strval(...), array_column($items, 'opportunity_type')))),
            'opportunities' => $items,
            'priority' => $ranked[0] ?? null,
            'priority_score' => [] === $scores ? null : max($scores),
            'active_task_id' => false === $active ? null : $active['id'],
            'active_task_status' => false === $active ? null : $active['status'],
            'cooldown_until' => false === $cooldown ? null : $cooldown,
        ];
    }

    public function count(string $tenant, ?string $type, ?string $locale, string $status): int
    {
        [$where, $params] = $this->filter($tenant, $type, $locale, $status);

        return (int) $this->connection->fetchOne(
            \sprintf('SELECT count(*) FROM %s.cf_seo_opportunities WHERE %s', Schema::cf($tenant), $where),
            $params,
        );
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function list(string $tenant, ?string $type, ?string $locale, string $status, int $limit, int $offset): array
    {
        [$where, $params] = $this->filter($tenant, $type, $locale, $status);

        return $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT id, opportunity_type, locale, url, keyword, avg_position, impressions, ctr, priority,
                        priority_score, optimization_goal, status, task_id, resolved_at
                 FROM %s.cf_seo_opportunities
                 WHERE %s
                 ORDER BY priority_score DESC NULLS LAST, impressions DESC NULLS LAST, avg_position ASC NULLS LAST, id
                 LIMIT :row_limit OFFSET :row_offset',
                Schema::cf($tenant),
                $where,
            ),
            $params + ['row_limit' => $limit, 'row_offset' => $offset],
            ['row_limit' => ParameterType::INTEGER, 'row_offset' => ParameterType::INTEGER],
        );
    }

    /**
     * URL-Pfade, die in mehr als einem Markt eine offene Opportunity haben (weder ignoriert noch erledigt).
     *
     * @return list<string>
     */
    public function multiLocalePaths(string $tenant): array
    {
        return array_map(strval(...), $this->connection->fetchFirstColumn(
            \sprintf(
                "SELECT regexp_replace(url, '^https?://[^/]+', '') AS path
                 FROM %s.cf_seo_opportunities
                 WHERE status NOT IN ('ignored', 'resolved')
                 GROUP BY path
                 HAVING count(DISTINCT locale) > 1",
                Schema::cf($tenant),
            ),
        ));
    }

    /**
     * @param list<int> $ids
     */
    public function ignore(string $tenant, array $ids): void
    {
        $this->connection->executeStatement(
            \sprintf("UPDATE %s.cf_seo_opportunities SET status = 'ignored', updated_at = clock_timestamp() WHERE id IN (?)", Schema::cf($tenant)),
            [$ids],
            [ArrayParameterType::INTEGER],
        );
    }

    /**
     * @return array{string, array<string, string>}
     */
    private function filter(string $tenant, ?string $type, ?string $locale, string $status, ?string $group = null): array
    {
        $where = ['tenant = :tenant'];
        $params = ['tenant' => $tenant];
        if (null !== $type) {
            $where[] = 'opportunity_type = :type';
            $params['type'] = $type;
        }
        if (null !== $locale) {
            $where[] = 'locale = :locale';
            $params['locale'] = $locale;
        }
        if ('all' !== $status) {
            $where[] = 'status = :status';
            $params['status'] = $status;
        }
        if (null !== $group) {
            $where[] = $this->typeCondition($group);
        }

        return [implode(' AND ', $where), $params];
    }

    /**
     * Anzahl offener Seiten (je Markt und URL) pro Reiter, für die Reiterleiste.
     *
     * @return array<string, int>
     */
    public function countsByGroup(string $tenant): array
    {
        $counts = [];
        foreach (array_keys(OpportunityGroup::TYPES) as $group) {
            $counts[$group] = $this->countGrouped($tenant, null, null, $group);
        }

        return $counts;
    }

    /**
     * Bedingung "opportunity_type IN (...)" für einen Reiter. Die Werte sind Konstanten aus
     * OpportunityGroup, nie Eingaben.
     */
    private function typeCondition(string $group): string
    {
        return \sprintf("opportunity_type IN ('%s')", implode("', '", OpportunityGroup::types($group)));
    }

    /**
     * Wie typeCondition(), mit führendem " AND" für eine bestehende WHERE-Klausel, leer ohne Reiter.
     */
    private function typeClause(?string $group): string
    {
        return null === $group ? '' : ' AND '.$this->typeCondition($group);
    }
}
