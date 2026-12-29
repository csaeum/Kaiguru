<?php

declare(strict_types=1);

namespace App\Settings;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Begriffs-Kontext (`cf_term_context`): Disambiguierung mehrdeutiger Fachbegriffe für Agent 2 und 3.
 * Die Wikidata-Zuordnung und die Glossar-URLs werden bewusst NICHT vom allgemeinen Speichern angefasst,
 * damit ein geänderter Kontext-Text nie eine gepflegte Zuordnung löscht.
 */
final class TermContextRepository
{
    public const LOCALES = ['de-DE', 'de-AT', 'de-CH', 'en-INT'];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function all(string $tenant): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT term, context, facts, source_url, source_label, glossary_urls::text AS glossary_urls,
                        to_json(synonyms)::text AS synonyms, wikidata_id, wikidata_label, wikidata_label_en, gnd_id, wikipedia_url, wikipedia_url_en, updated_at
                 FROM %s.cf_term_context ORDER BY term',
                Schema::cf($tenant),
            ),
        );

        foreach ($rows as &$row) {
            $row['glossary_urls'] = self::decode($row['glossary_urls']);
            $row['synonyms'] = array_values(array_map('strval', self::decode($row['synonyms'])));
        }

        return $rows;
    }

    /**
     * @param list<string> $synonyms
     */
    public function save(string $tenant, string $term, string $context, string $facts, string $sourceUrl, string $sourceLabel, array $synonyms): void
    {
        $this->connection->executeStatement(
            \sprintf(
                'INSERT INTO %s.cf_term_context (term, context, facts, source_url, source_label, synonyms)
                 VALUES (?, ?, ?, ?, ?, ARRAY(SELECT jsonb_array_elements_text(?::jsonb)))
                 ON CONFLICT (term) DO UPDATE SET context = EXCLUDED.context, facts = EXCLUDED.facts, source_url = EXCLUDED.source_url,
                     source_label = EXCLUDED.source_label, synonyms = EXCLUDED.synonyms, updated_at = now()',
                Schema::cf($tenant),
            ),
            [$term, $context, '' === $facts ? null : $facts, '' === $sourceUrl ? null : $sourceUrl, '' === $sourceLabel ? null : $sourceLabel, json_encode($synonyms, \JSON_UNESCAPED_UNICODE | \JSON_THROW_ON_ERROR)],
        );
    }

    /**
     * @param array<string, string> $urls leere Werte werden nicht gespeichert
     */
    public function setGlossaryUrls(string $tenant, string $term, array $urls): bool
    {
        return $this->connection->executeStatement(
            \sprintf('UPDATE %s.cf_term_context SET glossary_urls = ?::jsonb, updated_at = now() WHERE term = ?', Schema::cf($tenant)),
            [json_encode(array_filter($urls, static fn (string $url): bool => '' !== $url), \JSON_FORCE_OBJECT | \JSON_UNESCAPED_SLASHES | \JSON_THROW_ON_ERROR), $term],
        ) > 0;
    }

    public function delete(string $tenant, string $term): bool
    {
        return $this->connection->executeStatement(
            \sprintf('DELETE FROM %s.cf_term_context WHERE term = ?', Schema::cf($tenant)),
            [$term],
        ) > 0;
    }

    /**
     * Speichert eine bestätigte Zuordnung. Die Wikipedia-Zusammenfassung füllt `facts` nur, wenn dort noch
     * nichts steht: ein von Hand gepflegter Faktentext wird nie überschrieben.
     */
    public function setWikidata(string $tenant, string $term, string $qid, ?string $label, ?string $gndId, ?string $wikipediaUrl, ?string $factsSuggestion, ?string $labelEn = null, ?string $wikipediaUrlEn = null): bool
    {
        return $this->connection->executeStatement(
            \sprintf(
                'UPDATE %s.cf_term_context SET wikidata_id = ?, wikidata_label = ?, gnd_id = ?, wikipedia_url = ?,
                     wikidata_label_en = ?, wikipedia_url_en = ?, facts = COALESCE(facts, ?), updated_at = now() WHERE term = ?',
                Schema::cf($tenant),
            ),
            [$qid, $label, $gndId, $wikipediaUrl, $labelEn, $wikipediaUrlEn, $factsSuggestion, $term],
        ) > 0;
    }

    public function clearWikidata(string $tenant, string $term): bool
    {
        return $this->connection->executeStatement(
            \sprintf('UPDATE %s.cf_term_context SET wikidata_id = NULL, wikidata_label = NULL, wikidata_label_en = NULL, gnd_id = NULL, wikipedia_url = NULL, wikipedia_url_en = NULL, updated_at = now() WHERE term = ?', Schema::cf($tenant)),
            [$term],
        ) > 0;
    }

    /**
     * @return array<mixed>
     */
    private static function decode(mixed $value): array
    {
        $data = \is_string($value) ? json_decode($value, true) : $value;

        return \is_array($data) ? $data : [];
    }
}
