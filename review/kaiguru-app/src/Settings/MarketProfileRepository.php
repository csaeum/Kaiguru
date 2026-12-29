<?php

declare(strict_types=1);

namespace App\Settings;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Markt-Profile (`market_profiles`): Hinweis und Glossar je Locale. Ebene 2 des Prompt-Aufbaus,
 * Agent 3 setzt beides bei jeder Generierung in den System-Prompt ein.
 */
final class MarketProfileRepository
{
    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array{locale: string, sales_channel: ?string, extra_prompt: string, glossary: array<string, string>, glossary_text: string, updated_at: ?string}>
     */
    public function all(string $tenant): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf('SELECT locale, sales_channel, extra_prompt, glossary, updated_at FROM %s.market_profiles ORDER BY locale', Schema::cf($tenant)),
        );

        $profiles = [];
        foreach ($rows as $row) {
            $glossary = self::decode($row['glossary']);
            $profiles[] = [
                'locale' => (string) $row['locale'],
                'sales_channel' => $row['sales_channel'],
                'extra_prompt' => (string) $row['extra_prompt'],
                'glossary' => $glossary,
                'glossary_text' => self::toText($glossary),
                'updated_at' => $row['updated_at'],
            ];
        }

        return $profiles;
    }

    /**
     * @param array<string, string> $glossary
     */
    public function update(string $tenant, string $locale, string $extraPrompt, array $glossary): bool
    {
        return $this->connection->executeStatement(
            \sprintf('UPDATE %s.market_profiles SET extra_prompt = ?, glossary = ?::jsonb, updated_at = now() WHERE locale = ?', Schema::cf($tenant)),
            [trim($extraPrompt), json_encode($glossary, \JSON_FORCE_OBJECT | \JSON_UNESCAPED_UNICODE | \JSON_THROW_ON_ERROR), $locale],
        ) > 0;
    }

    /**
     * Eine Zeile je Begriff im Format „Standardbegriff | regionaler Begriff“. Zeilen ohne `|` oder mit
     * leerer Seite werden übergangen.
     *
     * @return array<string, string>
     */
    public static function parseGlossary(string $text): array
    {
        $glossary = [];
        foreach (preg_split('/\R/', $text) ?: [] as $line) {
            if (!str_contains($line, '|')) {
                continue;
            }
            [$term, $regional] = array_map('trim', explode('|', $line, 2));
            if ('' !== $term && '' !== $regional) {
                $glossary[$term] = $regional;
            }
        }

        return $glossary;
    }

    /**
     * @param array<string, string> $glossary
     */
    private static function toText(array $glossary): string
    {
        $lines = [];
        foreach ($glossary as $term => $regional) {
            $lines[] = $term.' | '.$regional;
        }

        return implode("\n", $lines);
    }

    /**
     * @return array<string, string>
     */
    private static function decode(mixed $value): array
    {
        $data = \is_string($value) ? json_decode($value, true) : $value;

        return \is_array($data) ? array_map('strval', $data) : [];
    }
}
