<?php

declare(strict_types=1);

namespace App\Settings;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Prompt-Texte der Agenten (`prompt_texts`). Die Datenbank hat Vorrang vor den Dateien in
 * `agents/agent3/prompts/`, eine Änderung wirkt beim nächsten Agentenlauf ohne Neustart.
 */
final class PromptRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function all(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT prompt_key, category, description, body, updated_at FROM %s.prompt_texts ORDER BY category, prompt_key', Schema::cf($tenant)),
        );
    }

    public function update(string $tenant, string $key, string $body): bool
    {
        return $this->connection->executeStatement(
            \sprintf('UPDATE %s.prompt_texts SET body = ?, updated_at = now() WHERE prompt_key = ?', Schema::cf($tenant)),
            [$body, $key],
        ) > 0;
    }
}
