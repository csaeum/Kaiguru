<?php

declare(strict_types=1);

namespace App\Settings;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;

/**
 * Eigene Domains je Markt für die DataForSEO-Abfragen (`dataforseo_own_domains`). Die drei Limits
 * steuern direkt, wie viel die wöchentlichen und monatlichen Läufe kosten.
 */
final class DataForSeoDomainRepository
{
    /** Höchster Wert, den die Pipelines annehmen (`capped_limit()` kappt ebenfalls bei 1000). */
    public const MAX_LIMIT = 1000;

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array{sales_channel: string, urlpattern: string, sengine: ?string, keyword_limit: int, ai_keyword_limit: int, keyword_ideas_limit: int, active: bool, updated_at: ?string}>
     */
    public function all(string $tenant): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT sales_channel, urlpattern, sengine, keyword_limit, ai_keyword_limit, keyword_ideas_limit, active, updated_at
                 FROM %s.dataforseo_own_domains ORDER BY sales_channel',
                Schema::dwh($tenant),
            ),
        );

        return array_map(static fn (array $row): array => [
            'sales_channel' => (string) $row['sales_channel'],
            'urlpattern' => (string) $row['urlpattern'],
            'sengine' => null === $row['sengine'] ? null : (string) $row['sengine'],
            'keyword_limit' => (int) $row['keyword_limit'],
            'ai_keyword_limit' => (int) $row['ai_keyword_limit'],
            'keyword_ideas_limit' => (int) $row['keyword_ideas_limit'],
            'active' => (bool) $row['active'],
            'updated_at' => null === $row['updated_at'] ? null : (string) $row['updated_at'],
        ], $rows);
    }

    /**
     * Gibt false zurück, wenn es den Markt nicht gibt.
     *
     * @throws \InvalidArgumentException bei einem Limit außerhalb von 0 bis MAX_LIMIT
     */
    public function update(string $tenant, string $channel, int $keywordLimit, int $aiKeywordLimit, int $keywordIdeasLimit, bool $active): bool
    {
        foreach ([$keywordLimit, $aiKeywordLimit, $keywordIdeasLimit] as $limit) {
            if ($limit < 0 || $limit > self::MAX_LIMIT) {
                throw new \InvalidArgumentException(\sprintf('Ein Limit muss zwischen 0 und %d liegen.', self::MAX_LIMIT));
            }
        }

        return $this->connection->executeStatement(
            \sprintf(
                'UPDATE %s.dataforseo_own_domains
                 SET keyword_limit = ?, ai_keyword_limit = ?, keyword_ideas_limit = ?, active = ?, updated_at = now()
                 WHERE sales_channel = ?',
                Schema::dwh($tenant),
            ),
            [$keywordLimit, $aiKeywordLimit, $keywordIdeasLimit, $active, $channel],
            [ParameterType::INTEGER, ParameterType::INTEGER, ParameterType::INTEGER, ParameterType::BOOLEAN, ParameterType::STRING],
        ) > 0;
    }
}
