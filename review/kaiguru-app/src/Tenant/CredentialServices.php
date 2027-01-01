<?php

declare(strict_types=1);

namespace App\Tenant;

/**
 * Welche Zugangsdaten es je Dienst gibt. Abgeleitet aus den echten `creds[...]`-Zugriffen der
 * Pipelines und Agenten (siehe `review/cf-review/app/routes_tenants.py`). Die Platzhalter sind
 * nur Formatbeispiele, keine echten Werte.
 *
 * Typ `json` ist ein JSON-Objekt (zum Beispiel je Markt), Typ `text` ein einzelner String.
 *
 * @phpstan-type Field array{key: string, label: string, type: 'text'|'json', placeholder: string}
 */
final class CredentialServices
{
    /** Nur echte Geheimwerte werden maskiert, URLs, Domains und Marktcodes bleiben lesbar. */
    private const SENSITIVE_KEYS = ['client_id', 'client_secret', 'key', 'api_key', 'token', 'token_auth', 'refresh_token', 'developer_token', 'password'];

    /** JSON-Felder, deren Schlüssel Marktcodes sind. Bei `domain_markets` stehen die Marktcodes in den Werten. */
    public const MARKET_KEYED_FIELDS = ['properties', 'sites', 'domains', 'sitemap_urls'];

    /** Diese Felder werden im Google-Reiter nur im gemeinsamen Block gezeigt, nie doppelt. */
    public const GOOGLE_SHARED_KEYS = ['client_id', 'client_secret'];

    /**
     * Reine Gruppierung der Reiter. GSC und Google Ads bleiben zwei getrennte Datensätze.
     *
     * @var array<string, array{label: string, services: list<string>}>
     */
    public const GROUPS = [
        'google' => ['label' => 'Google', 'services' => ['gsc', 'google_ads']],
        'matomo' => ['label' => 'Matomo', 'services' => ['matomo']],
        'shopware' => ['label' => 'Shopware', 'services' => ['shopware_read', 'shopware_write']],
        'dataforseo' => ['label' => 'DataForSEO', 'services' => ['dataforseo']],
        'sitecrawl' => ['label' => 'Sitecrawl', 'services' => ['sitecrawl']],
        'sulu' => ['label' => 'Sulu', 'services' => ['sulu']],
        'bing' => ['label' => 'Bing', 'services' => ['bing_webmaster']],
    ];

    /**
     * @return array<string, array{label: string, fields: list<Field>}>
     */
    public static function all(): array
    {
        $text = static fn (string $key, string $label, string $placeholder = '...'): array => ['key' => $key, 'label' => $label, 'type' => 'text', 'placeholder' => $placeholder];
        $json = static fn (string $key, string $label, string $placeholder): array => ['key' => $key, 'label' => $label, 'type' => 'json', 'placeholder' => $placeholder];
        $oauth = [$text('client_id', 'Client ID'), $text('client_secret', 'Client Secret'), $text('refresh_token', 'Refresh Token')];
        $shopware = [
            $text('api_url', 'API-URL (ohne /api-Suffix)', 'https://www.example.de'),
            $text('client_id', 'Client ID'),
            $text('client_secret', 'Client Secret'),
        ];

        return [
            'gsc' => ['label' => 'Google Search Console', 'fields' => [...$oauth, $json('properties', 'Properties (JSON, pro Markt)', '{"de": "sc-domain:example.de", "at": "sc-domain:example.at", "international": "sc-domain:example.com"}')]],
            'matomo' => ['label' => 'Matomo', 'fields' => [
                $text('api_url', 'Matomo-Adresse', 'https://matomo.example.com/index.php'),
                $text('token_auth', 'Token Auth'),
                $json('sites', 'Sites (JSON, pro Markt)', '{"de": {"idsite": 1, "start": "2026-01-01"}, "at": {"idsite": 2, "start": "2026-01-01"}, "international": {"idsite": 3, "start": "2026-01-01"}}'),
            ]],
            'shopware_read' => ['label' => 'Shopware (Lesezugriff)', 'fields' => [
                ...$shopware,
                $json('domain_markets', 'Domain-Markt-Zuordnung (JSON)', '{"example.de": "de", "example.at": "at", "example.ch": "ch", "example.com": "international"}'),
            ]],
            'shopware_write' => ['label' => 'Shopware (Schreibzugriff, Agent 5)', 'fields' => $shopware],
            'sitecrawl' => ['label' => 'Sitecrawl (Domains + optional abweichende Sitemap-URLs)', 'fields' => [
                $json('domains', 'Domains (JSON, pro Markt)', '{"de": "https://www.example.de", "at": "https://www.example.at"}'),
                $json('sitemap_urls', 'Abweichende Sitemap-URLs (JSON, optional)', '{"at": "https://www.example.at/sitemap_fdfdfd.xml"}'),
            ]],
            'dataforseo' => ['label' => 'DataForSEO', 'fields' => [$text('login', 'Login'), $text('password', 'Passwort')]],
            'google_ads' => ['label' => 'Google Ads', 'fields' => [
                $text('client_id', 'Client ID'),
                $text('client_secret', 'Client Secret'),
                $text('refresh_token', 'Refresh Token'),
                $text('developer_token', 'Developer Token'),
                $text('login_customer_id', 'Login Customer ID (MCC, falls vorhanden)', '1234567890'),
                $text('customer_id', 'Customer ID', '9876543210'),
            ]],
            'sulu' => ['label' => 'Sulu CMS (MCP-Server)', 'fields' => [
                $text('mcp_server_url', 'MCP-Server-URL', 'https://sulu.example.de/admin/mcp'),
                $text('client_id', 'Client ID'),
                $text('client_secret', 'Client Secret'),
                $text('refresh_token', 'Refresh Token'),
            ]],
            'bing_webmaster' => ['label' => 'Bing Webmaster Tools', 'fields' => [
                $text('api_key', 'API-Schlüssel'),
                $json('sites', 'Sites (JSON, pro Markt)', '{"de": "https://www.example.de/", "at": "https://www.example.at/"}'),
            ]],
        ];
    }

    /**
     * Marktcodes, die in einem Feldwert vorkommen. Leer bei Feldern ohne Marktbezug.
     *
     * @param array<array-key, mixed> $value
     *
     * @return list<string>
     */
    public static function marketCodes(string $fieldKey, array $value): array
    {
        $codes = match (true) {
            'domain_markets' === $fieldKey => array_values($value),
            \in_array($fieldKey, self::MARKET_KEYED_FIELDS, true) => array_keys($value),
            default => [],
        };

        return array_values(array_unique(array_map(static fn (mixed $code): string => \is_scalar($code) ? (string) $code : get_debug_type($code), $codes)));
    }

    public static function isSensitive(string $fieldKey): bool
    {
        return \in_array(strtolower($fieldKey), self::SENSITIVE_KEYS, true);
    }

    /** Nie der volle Wert: nur Anfang und Ende zur Wiedererkennung. */
    public static function mask(string $value): string
    {
        return mb_strlen($value) > 10 ? mb_substr($value, 0, 5).'...'.mb_substr($value, -5) : $value;
    }
}
