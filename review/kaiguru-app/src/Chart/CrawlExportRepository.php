<?php

declare(strict_types=1);

namespace App\Chart;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Daten der Seite „Crawl-Export“: Stand des letzten Spider-Laufs je Markt und die Zeilen der CSV-Downloads.
 *
 * Die Zeilen stammen aus den Tabellen des wöchentlichen Sitecrawls und ändern sich erst mit dem nächsten Crawl,
 * der wirklich funktioniert hat (site_pages, site_sd_issues, site_broken_external_links, site_internal_links,
 * site_crawl_runs).
 */
final class CrawlExportRepository
{
    /**
     * Download-Arten: Dateiname-Teil => Titel, Kopfzeile und Abfrage. Die SELECT-Listen sind fest, kein Teil davon
     * kommt aus einer Eingabe. `%s` ist das Schema des Mandanten, der Markt ist der einzige Parameter.
     *
     * @var array<string, array{label: string, description: string, header: list<string>, sql: string}>
     */
    private const KINDS = [
        'fehler' => [
            'label' => 'Fehler und Warnungen',
            'description' => 'Meldungen der Prüfung strukturierter Daten (Schema.org und Googles Rich-Result-Regeln) je Seite, mit Text der Meldung.',
            'header' => ['Markt', 'URL', 'Seitentyp', 'Schweregrad', 'Funktion', 'Meldung', 'Anzahl'],
            'sql' => "SELECT i.sales_channel, i.url, p.page_type, i.severity, i.validation_type, i.problem, i.occurrences
                      FROM %1\$s.site_sd_issues i
                      LEFT JOIN %1\$s.site_pages p ON p.sales_channel = i.sales_channel AND p.url = i.url
                      WHERE i.sales_channel = ?
                      ORDER BY CASE i.severity WHEN 'Fehler' THEN 0 WHEN 'Warnung' THEN 1 ELSE 2 END, i.url, i.problem",
        ],
        'seiten' => [
            'label' => 'Alle Seiten',
            'description' => 'Der ganze Crawl je Seite: Status, Indexierbarkeit, Klicktiefe, Seitentyp, Titel, Überschrift, Canonical und Zähler der strukturierten Daten.',
            'header' => [
                'Markt', 'URL', 'Status', 'Indexierbar', 'Klicktiefe', 'Interne Links auf die Seite', 'Seitentyp', 'Titel',
                'H1', 'Wörter', 'Meta-Description', 'Meta-Keywords', 'Canonical', 'Schema.org-Typen', 'Fehler',
                'Warnungen', 'Rich-Result-Fehler', 'Rich-Result-Warnungen', 'Rich-Result-Funktionen', 'Gecrawlt am',
            ],
            'sql' => 'SELECT sales_channel, url, status_code, indexable, crawl_depth, unique_inlinks, page_type, title,
                             h1, word_count, meta_description, meta_keywords, canonical_url, sd_types, sd_errors,
                             sd_warnings, sd_rich_errors, sd_rich_warnings, sd_features, crawled_at
                      FROM %1$s.site_pages
                      WHERE sales_channel = ?
                      ORDER BY url',
        ],
        'kaputte-links' => [
            'label' => 'Kaputte externe Links',
            'description' => 'Externe Linkziele ohne Antwort oder mit Fehlerstatus (ohne 403, das ist meist Bot-Schutz), mit der Seite, die verlinkt.',
            'header' => ['Markt', 'Seite', 'Ziel', 'Status', 'Ankertext', 'Gecrawlt am'],
            'sql' => 'SELECT sales_channel, source_url, target_url, target_status, anchor_text, crawled_at
                      FROM %1$s.site_broken_external_links
                      WHERE sales_channel = ?
                      ORDER BY source_url, target_url',
        ],
        'interne-links' => [
            'label' => 'Interne Links',
            'description' => 'Jeder interne Link mit Quelle, Ziel und Ankertext. Große Datei, rund 200.000 Zeilen je Markt.',
            'header' => ['Markt', 'Quelle', 'Ziel', 'Ankertext', 'Gecrawlt am'],
            'sql' => 'SELECT sales_channel, source_url, target_url, anchor_text, crawled_at
                      FROM %1$s.site_internal_links
                      WHERE sales_channel = ?
                      ORDER BY source_url, target_url',
        ],
    ];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<string> gültige Download-Arten
     */
    public static function kinds(): array
    {
        return array_keys(self::KINDS);
    }

    /**
     * @return array{label: string, description: string, header: list<string>}|null
     */
    public static function describe(string $kind): ?array
    {
        if (!isset(self::KINDS[$kind])) {
            return null;
        }

        return [
            'label' => self::KINDS[$kind]['label'],
            'description' => self::KINDS[$kind]['description'],
            'header' => self::KINDS[$kind]['header'],
        ];
    }

    /**
     * Letzter Spider-Lauf je Markt.
     *
     * @return array<string, array{last_attempt_at: string, last_success_at: ?string, last_status: string, spider_seconds: ?int, pages: ?int, message: ?string}>
     */
    public function runs(string $tenant): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                'SELECT sales_channel, last_attempt_at, last_success_at, last_status, spider_seconds, pages, message
                 FROM %s.site_crawl_runs',
                Schema::dwh($tenant),
            ),
        );

        $runs = [];
        foreach ($rows as $r) {
            $runs[(string) $r['sales_channel']] = [
                'last_attempt_at' => (string) $r['last_attempt_at'],
                'last_success_at' => null === $r['last_success_at'] ? null : (string) $r['last_success_at'],
                'last_status' => (string) $r['last_status'],
                'spider_seconds' => null === $r['spider_seconds'] ? null : (int) $r['spider_seconds'],
                'pages' => null === $r['pages'] ? null : (int) $r['pages'],
                'message' => null === $r['message'] ? null : (string) $r['message'],
            ];
        }

        return $runs;
    }

    /**
     * Mengen je Markt für die Übersicht.
     *
     * @return array<string, array{pages: int, pages_with_errors: int, pages_with_warnings: int, broken_links: int}>
     */
    public function counts(string $tenant): array
    {
        $schema = Schema::dwh($tenant);
        $counts = [];
        $blank = ['pages' => 0, 'pages_with_errors' => 0, 'pages_with_warnings' => 0, 'broken_links' => 0];

        foreach ($this->connection->fetchAllAssociative(
            \sprintf('SELECT sales_channel, count(*) AS n FROM %s.site_pages GROUP BY sales_channel', $schema),
        ) as $r) {
            $counts[(string) $r['sales_channel']] = ['pages' => (int) $r['n']] + $blank;
        }
        foreach ($this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT sales_channel,
                        count(DISTINCT url) FILTER (WHERE severity = 'Fehler') AS errors,
                        count(DISTINCT url) FILTER (WHERE severity = 'Warnung') AS warnings
                 FROM %s.site_sd_issues GROUP BY sales_channel",
                $schema,
            ),
        ) as $r) {
            $channel = (string) $r['sales_channel'];
            $counts[$channel] = ['pages_with_errors' => (int) $r['errors'], 'pages_with_warnings' => (int) $r['warnings']] + ($counts[$channel] ?? $blank);
        }
        foreach ($this->connection->fetchAllAssociative(
            \sprintf('SELECT sales_channel, count(*) AS n FROM %s.site_broken_external_links GROUP BY sales_channel', $schema),
        ) as $r) {
            $channel = (string) $r['sales_channel'];
            $counts[$channel] = ['broken_links' => (int) $r['n']] + ($counts[$channel] ?? $blank);
        }

        return $counts;
    }

    /**
     * Häufigste Meldungen eines Markts: Fehler zuerst, dann nach Zahl der betroffenen Seiten.
     *
     * @return list<array{severity: string, validation_type: ?string, problem: string, pages: int, occurrences: int}>
     */
    public function topIssues(string $tenant, string $channel, int $limit = 15): array
    {
        $rows = $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT severity, validation_type, problem, count(DISTINCT url) AS pages, sum(occurrences) AS occurrences
                 FROM %s.site_sd_issues
                 WHERE sales_channel = ?
                 GROUP BY severity, validation_type, problem
                 ORDER BY CASE severity WHEN 'Fehler' THEN 0 WHEN 'Warnung' THEN 1 ELSE 2 END, count(DISTINCT url) DESC, problem
                 LIMIT %d",
                Schema::dwh($tenant),
                $limit,
            ),
            [$channel],
        );

        return array_map(static fn (array $r): array => [
            'severity' => (string) $r['severity'],
            'validation_type' => null === $r['validation_type'] ? null : (string) $r['validation_type'],
            'problem' => (string) $r['problem'],
            'pages' => (int) $r['pages'],
            'occurrences' => (int) $r['occurrences'],
        ], $rows);
    }

    /**
     * Zeilen eines Downloads, eine nach der anderen aus der Datenbank (nichts wird als Liste im Speicher gehalten).
     * Werte sind Text, Zahlen oder null, Wahrheitswerte kommen als „ja“/„nein“.
     *
     * @return \Generator<int, list<string|int|null>>
     */
    public function rows(string $tenant, string $channel, string $kind): \Generator
    {
        if (!isset(self::KINDS[$kind])) {
            throw new \InvalidArgumentException('Unbekannte Download-Art.');
        }

        $sql = \sprintf(self::KINDS[$kind]['sql'], Schema::dwh($tenant));
        foreach ($this->connection->iterateNumeric($sql, [$channel]) as $row) {
            yield array_map(static fn (mixed $v): string|int|null => match (true) {
                \is_bool($v) => $v ? 'ja' : 'nein',
                null === $v || \is_int($v) => $v,
                default => (string) $v,
            }, $row);
        }
    }
}
