<?php

declare(strict_types=1);

namespace App\Task;

use App\Tenant\Market;
use App\Tenant\Schema;
use Doctrine\DBAL\ArrayParameterType;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;

/**
 * Legt Aufgaben an. Eine neue Aufgabe startet noch keinen Agenten, das tut erst der Statuswechsel.
 */
final class TaskCreator
{
    public function __construct(private readonly Connection $connection)
    {
    }

    public function create(string $tenant, NewTask $task): int
    {
        return $this->insert($this->connection, $tenant, $task, null, null);
    }

    /**
     * Legt die Aufgabe an und setzt alle Opportunities der Gruppe auf angenommen, ganz oder gar nicht.
     *
     * @param array{cms_id: mixed, opp_ids: list<int>} $group
     *
     * @throws OpportunityAlreadyTaken
     */
    public function createFromOpportunityGroup(string $tenant, array $group, NewTask $task): int
    {
        $cf = Schema::cf($tenant);
        $cmsId = null === $group['cms_id'] ? null : (string) $group['cms_id'];

        return $this->connection->transactional(function (Connection $connection) use ($tenant, $cf, $group, $task, $cmsId): int {
            $taskId = $this->insert($connection, $tenant, $task, $cmsId, $group['opp_ids'][0]);

            // The row lock makes a second submit wait here and then find nothing left to accept.
            $accepted = $connection->executeStatement(
                "UPDATE {$cf}.cf_seo_opportunities SET status = 'accepted', task_id = ?, updated_at = clock_timestamp()
                 WHERE tenant = ? AND status = 'new' AND id IN (?)",
                [$taskId, $tenant, $group['opp_ids']],
                [ParameterType::INTEGER, ParameterType::STRING, ArrayParameterType::INTEGER],
            );
            if (0 === (int) $accepted) {
                throw new OpportunityAlreadyTaken();
            }

            return $taskId;
        });
    }

    private function insert(Connection $connection, string $tenant, NewTask $task, ?string $cmsId, ?int $opportunityId): int
    {
        $cf = Schema::cf($tenant);
        $hint = $this->missingDataHint($tenant, $task, $cmsId);
        $prompt = implode("\n\n", array_filter([$task->customPrompt, $hint], static fn (?string $part): bool => null !== $part));

        return (int) $connection->fetchOne(
            <<<SQL
                INSERT INTO {$cf}.cf_tasks
                    (tenant, title, cms_type, locale, url, cms_id, opportunity_id, priority, create_social_posts,
                     analyze_competitors, notes, custom_prompt, task_type, auto_advance, created_by)
                VALUES
                    (:tenant, :title, :cms_type, :locale, :url, :cms_id, :opportunity_id, :priority, :social,
                     :competitors, :notes, :custom_prompt, :task_type, :auto_advance, :created_by)
                RETURNING id
                SQL,
            [
                'tenant' => $tenant,
                'title' => $task->title,
                'cms_type' => $task->cmsType,
                'locale' => $task->locale,
                'url' => $task->url,
                'cms_id' => $cmsId,
                'opportunity_id' => $opportunityId,
                'priority' => $task->priority,
                'social' => $task->createSocialPosts,
                'competitors' => $task->analyzeCompetitors,
                'notes' => $task->notes ?? '',
                'custom_prompt' => '' === $prompt ? null : $prompt,
                'task_type' => $task->taskType,
                'auto_advance' => $task->autoAdvance,
                'created_by' => $task->createdBy,
            ],
            ['social' => ParameterType::BOOLEAN, 'competitors' => ParameterType::BOOLEAN, 'auto_advance' => ParameterType::BOOLEAN],
        );
    }

    /**
     * In der Pflege hinterlegte fehlende Daten gehen als Hinweis an den Agenten.
     */
    private function missingDataHint(string $tenant, NewTask $task, ?string $cmsId): ?string
    {
        $source = [
            'shopware_product' => ['cf_product_data', 'product_id', 'Produktpflege'],
            'shopware_category' => ['cf_category_data', 'category_id', 'Kategoriepflege'],
        ][$task->cmsType] ?? null;
        if (null === $source || null === $cmsId) {
            return null;
        }

        [$table, $idColumn, $label] = $source;
        $hints = $this->connection->fetchOne(
            \sprintf('SELECT missing_data_hints FROM %s.%s WHERE tenant = ? AND %s = ? AND sales_channel = ?', Schema::cf($tenant), $table, $idColumn),
            [$tenant, $cmsId, Market::CHANNELS[$task->locale]],
        );
        $hints = trim((string) $hints);

        return '' === $hints ? null : \sprintf('Fehlende Daten laut %s: %s', $label, $hints);
    }
}
