<?php

declare(strict_types=1);

namespace App\Draft;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Entwürfe und Feldvorlagen einer Aufgabe. Entwürfe aus dem Papierkorb und zu Aufgaben im Papierkorb gelten als nicht vorhanden.
 */
final class DraftRepository
{
    private const COLUMNS = 'id, task_id, platform, status, meta_title, meta_description, h1, body, extra,
                             array_to_json(target_keywords) AS target_keywords, qa_passed, qa_notes, rejection_reason, created_at, written_at';

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * Neuester Haupt-Entwurf, unabhängig vom Papierkorb der Aufgabe.
     *
     * @return array<string, mixed>|null
     */
    public function main(string $tenant, int $taskId): ?array
    {
        $draft = $this->connection->fetchAssociative(
            \sprintf(
                "SELECT %s FROM %s.content_drafts
                 WHERE task_id = ? AND (platform IS NULL OR platform = '') AND deleted_at IS NULL
                 ORDER BY id DESC LIMIT 1",
                self::COLUMNS,
                Schema::cf($tenant),
            ),
            [$taskId],
        );

        return false === $draft ? null : $this->decode($draft);
    }

    /**
     * @return array<string, array<string, mixed>> nach Plattform geschlüsselt
     */
    public function socials(string $tenant, int $taskId): array
    {
        $drafts = $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT %s FROM %s.content_drafts
                 WHERE task_id = ? AND platform IS NOT NULL AND platform != '' AND deleted_at IS NULL
                 ORDER BY id",
                self::COLUMNS,
                Schema::cf($tenant),
            ),
            [$taskId],
        );

        return array_column(array_map($this->decode(...), $drafts), null, 'platform');
    }

    /**
     * @return array<string, mixed>|null
     */
    public function find(string $tenant, int $taskId, int $draftId): ?array
    {
        $cf = Schema::cf($tenant);
        $draft = $this->connection->fetchAssociative(
            \sprintf(
                'SELECT %s FROM %s.content_drafts d
                 WHERE d.id = ? AND d.task_id = ? AND d.deleted_at IS NULL
                   AND EXISTS (SELECT 1 FROM %s.cf_tasks t WHERE t.id = d.task_id AND t.deleted_at IS NULL)',
                self::COLUMNS,
                $cf,
                $cf,
            ),
            [$draftId, $taskId],
        );

        return false === $draft ? null : $this->decode($draft);
    }

    /**
     * Schreibt ein Feld. Die Spalte kommt aus einer festen Liste, nie aus der Anfrage.
     *
     * @param string|list<string>|null $value
     */
    public function updateField(string $tenant, int $draftId, string $storeAs, string $fieldKey, string|array|null $value): void
    {
        $cf = Schema::cf($tenant);
        match ($storeAs) {
            'extra' => $this->connection->executeStatement(
                "UPDATE {$cf}.content_drafts SET extra = COALESCE(extra, '{}'::jsonb) || jsonb_build_object(?::text, ?::jsonb) WHERE id = ? AND deleted_at IS NULL",
                [$fieldKey, json_encode($value, \JSON_THROW_ON_ERROR), $draftId],
            ),
            'keywords' => $this->connection->executeStatement(
                "UPDATE {$cf}.content_drafts SET target_keywords = ARRAY(SELECT jsonb_array_elements_text(?::jsonb)) WHERE id = ? AND deleted_at IS NULL",
                [json_encode($value ?? [], \JSON_THROW_ON_ERROR), $draftId],
            ),
            'meta_title', 'meta_description', 'h1', 'body' => $this->connection->executeStatement(
                "UPDATE {$cf}.content_drafts SET {$storeAs} = ? WHERE id = ? AND deleted_at IS NULL",
                [$value, $draftId],
            ),
            default => throw new \InvalidArgumentException(\sprintf('Unknown store_as "%s".', $storeAs)),
        };
    }

    public function updateSocial(string $tenant, int $draftId, ?string $metaTitle, ?string $body): void
    {
        $this->connection->executeStatement(
            \sprintf("UPDATE %s.content_drafts SET meta_title = ?, body = ? WHERE id = ? AND platform IS NOT NULL AND platform != '' AND deleted_at IS NULL", Schema::cf($tenant)),
            [$metaTitle, $body, $draftId],
        );
    }

    /**
     * Auch inaktive Felder, ohne eigene Vorlagen der Erlebniswelt gelten die allgemeinen.
     *
     * @return list<array<string, mixed>>
     */
    public function fieldTemplates(string $tenant, string $contentType, string $erlebniswelt): array
    {
        $sql = \sprintf(
            'SELECT id, field_key, label, format, store_as, active, protected, target_kind, shopware_target, target_map
             FROM %s.field_templates
             WHERE content_type = ? AND erlebniswelt = ?
             ORDER BY sort_order, id',
            Schema::cf($tenant),
        );
        $rows = $this->connection->fetchAllAssociative($sql, [$contentType, $erlebniswelt]);
        if ([] === $rows && '' !== $erlebniswelt) {
            $rows = $this->connection->fetchAllAssociative($sql, [$contentType, '']);
        }

        return $rows;
    }

    /**
     * @param array<string, mixed> $draft
     *
     * @return array<string, mixed>
     */
    private function decode(array $draft): array
    {
        foreach (['extra', 'target_keywords'] as $column) {
            $draft[$column] = \is_string($draft[$column]) ? json_decode($draft[$column], true, 64, \JSON_THROW_ON_ERROR) : null;
        }

        return $draft;
    }
}
