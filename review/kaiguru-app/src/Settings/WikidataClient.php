<?php

declare(strict_types=1);

namespace App\Settings;

use Symfony\Contracts\HttpClient\Exception\ExceptionInterface;
use Symfony\Contracts\HttpClient\HttpClientInterface;

/**
 * Lesende Aufrufe gegen die öffentliche Wikidata- und Wikipedia-API, kein Schlüssel nötig. Der Client
 * wertet nichts aus und speichert nichts, eine Zuordnung entsteht erst nach der Bestätigung durch einen Menschen.
 */
final class WikidataClient
{
    private const API_URL = 'https://www.wikidata.org/w/api.php';
    private const ENTITY_URL = 'https://www.wikidata.org/wiki/Special:EntityData/%s.json';
    private const SUMMARY_URL = 'https://%s.wikipedia.org/api/rest_v1/page/summary/%s';
    private const USER_AGENT = 'Kaiguru/1.0 (https://github.com/csaeum/Kaiguru; SEO-Tooling, kein Bot-Crawling)';
    private const TIMEOUT = 10;

    public function __construct(private readonly HttpClientInterface $httpClient)
    {
    }

    public static function isQid(string $qid): bool
    {
        return 1 === preg_match('/^Q[1-9]\d{0,12}\z/', $qid);
    }

    /**
     * @return list<array{id: string, label: string, description: string, url: string}>
     *
     * @throws ExceptionInterface wenn Wikidata nicht antwortet
     */
    public function search(string $query, string $language = 'de', int $limit = 8): array
    {
        $query = trim($query);
        if ('' === $query) {
            return [];
        }
        $data = $this->get(self::API_URL, ['action' => 'wbsearchentities', 'search' => $query, 'language' => $language, 'format' => 'json', 'limit' => $limit]);

        $results = [];
        foreach (\is_array($data['search'] ?? null) ? $data['search'] : [] as $item) {
            if (!\is_array($item) || !\is_string($item['id'] ?? null) || !self::isQid($item['id'])) {
                continue;
            }
            $results[] = [
                'id' => $item['id'],
                'label' => \is_string($item['label'] ?? null) && '' !== $item['label'] ? $item['label'] : $item['id'],
                'description' => \is_string($item['description'] ?? null) ? $item['description'] : '',
                'url' => 'https://www.wikidata.org/wiki/'.$item['id'],
            ];
        }

        return $results;
    }

    /**
     * Die volle Entität für den Bestätigungsschritt: Bezeichnung (Rückfall Englisch), GND-ID (P227) und
     * der Wikipedia-Link in der Sprache. Null, wenn es die Q-ID nicht gibt.
     *
     * Zusätzlich kommen Bezeichnung und Wikipedia-Link auf Englisch mit (`label_en`, `wikipedia_url_en`),
     * ohne Rückfall: fehlt die englische Bezeichnung, ist `label_en` null.
     *
     * @return array{id: string, label: string, label_language: ?string, description: string, gnd_id: ?string, wikipedia_url: ?string, label_en: ?string, wikipedia_url_en: ?string, url: string}|null
     *
     * @throws ExceptionInterface wenn Wikidata nicht antwortet
     */
    public function entity(string $qid, string $language = 'de'): ?array
    {
        if (!self::isQid($qid)) {
            return null;
        }
        $data = $this->get(\sprintf(self::ENTITY_URL, $qid), [], true);
        $entity = $data['entities'][$qid] ?? null;
        if (!\is_array($entity)) {
            return null;
        }

        $label = self::localized($entity['labels'] ?? null, $language);
        $description = self::localized($entity['descriptions'] ?? null, $language);

        $gnd = null;
        foreach (\is_array($entity['claims']['P227'] ?? null) ? $entity['claims']['P227'] : [] as $claim) {
            $value = $claim['mainsnak']['datavalue']['value'] ?? null;
            if (\is_string($value) && '' !== $value) {
                $gnd = $value;
                break;
            }
        }

        $labelEn = $entity['labels']['en']['value'] ?? null;

        return [
            'id' => $qid,
            'label' => $label['value'] ?? $qid,
            'label_language' => $label['language'] ?? null,
            'description' => $description['value'] ?? '',
            'gnd_id' => $gnd,
            'wikipedia_url' => self::wikipediaUrl($entity, $language),
            'label_en' => \is_string($labelEn) && '' !== $labelEn ? $labelEn : null,
            'wikipedia_url_en' => self::wikipediaUrl($entity, 'en'),
            'url' => 'https://www.wikidata.org/wiki/'.$qid,
        ];
    }

    /**
     * @param array<mixed> $entity
     */
    private static function wikipediaUrl(array $entity, string $language): ?string
    {
        $title = $entity['sitelinks'][$language.'wiki']['title'] ?? null;

        return \is_string($title) && '' !== $title ? \sprintf('https://%s.wikipedia.org/wiki/%s', $language, str_replace(' ', '_', $title)) : null;
    }

    /**
     * Die Wikipedia-Zusammenfassung als Vorschlag für das Faktenfeld. Nur Artikel der Wikipedia in der
     * erwarteten Sprache werden abgerufen. Null bei jedem Fehler, der Bestätigungsschritt geht auch ohne.
     */
    public function summary(?string $wikipediaUrl, string $language = 'de'): ?string
    {
        if (null === $wikipediaUrl) {
            return null;
        }
        $parts = parse_url($wikipediaUrl);
        $title = basename((string) ($parts['path'] ?? ''));
        if ('https' !== ($parts['scheme'] ?? '') || ($language.'.wikipedia.org') !== ($parts['host'] ?? '') || '' === $title) {
            return null;
        }

        try {
            $data = $this->get(\sprintf(self::SUMMARY_URL, $language, rawurlencode(rawurldecode($title))));
        } catch (ExceptionInterface) {
            return null;
        }
        $extract = $data['extract'] ?? null;

        return \is_string($extract) && '' !== $extract ? $extract : null;
    }

    /**
     * @param array<string, scalar> $query
     *
     * @return array<mixed>
     *
     * @throws ExceptionInterface
     */
    private function get(string $url, array $query = [], bool $notFoundIsEmpty = false): array
    {
        $response = $this->httpClient->request('GET', $url, ['query' => $query, 'headers' => ['User-Agent' => self::USER_AGENT], 'timeout' => self::TIMEOUT]);
        if ($notFoundIsEmpty && 404 === $response->getStatusCode()) {
            return [];
        }

        return $response->toArray();
    }

    /**
     * @return array{value?: string, language?: string}
     */
    private static function localized(mixed $values, string $language): array
    {
        if (!\is_array($values)) {
            return [];
        }
        $entry = $values[$language] ?? $values['en'] ?? [];

        return \is_array($entry) ? $entry : [];
    }
}
