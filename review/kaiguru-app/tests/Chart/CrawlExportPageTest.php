<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\CrawlExportCsv;
use App\Chart\CrawlExportRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\DriverManager;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Crawl-Export: Übersicht, CSV-Downloads und Lauf-Status gegen das echte Schema.
 */
final class CrawlExportPageTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        // Isolated market so real rows of the CI database cannot disturb the counts.
        foreach (['site_pages', 'site_sd_issues', 'site_broken_external_links', 'site_internal_links', 'site_crawl_runs'] as $table) {
            $this->db->executeStatement("DELETE FROM demo.$table WHERE sales_channel = 'international'");
        }
        $this->db->executeStatement(
            "INSERT INTO demo.site_pages (sales_channel, url, page_type, status_code, indexable, title, sd_errors, sd_warnings)
             VALUES ('international', 'https://test.invalid/p/a', 'Produkt', 200, true, '=HYPERLINK(\"http://x\")', 2, 1),
                    ('international', 'https://test.invalid/p/b', 'Produkt', 200, false, 'Titel; mit Semikolon', 0, 0)",
        );
        $this->db->executeStatement(
            "INSERT INTO demo.site_sd_issues (sales_channel, url, severity, validation_type, problem, occurrences)
             VALUES ('international', 'https://test.invalid/p/a', 'Fehler', 'Google Product Merchant Listings', 'image: Ungültige URL', 3),
                    ('international', 'https://test.invalid/p/a', 'Warnung', 'Schema.org', 'gtin fehlt', 1),
                    ('international', 'https://test.invalid/p/c', 'Fehler', 'Google Product Merchant Listings', 'image: Ungültige URL', 1)",
        );
        $this->db->executeStatement(
            "INSERT INTO demo.site_broken_external_links (sales_channel, source_url, target_url, target_status, anchor_text)
             VALUES ('international', 'https://test.invalid/p/a', 'https://tot.invalid/', 404, 'Quelle')",
        );
        $this->db->executeStatement(
            "INSERT INTO demo.site_internal_links (sales_channel, source_url, target_url, anchor_text)
             VALUES ('international', 'https://test.invalid/p/a', 'https://test.invalid/p/b', 'weiter')",
        );
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function loginAdmin(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
    }

    private function addRun(string $status, ?string $successAt, string $message = ''): void
    {
        $this->db->executeStatement(
            "INSERT INTO demo.site_crawl_runs (sales_channel, last_attempt_at, last_success_at, last_status, spider_seconds, pages, message)
             VALUES ('international', '2026-12-21 08:00:00+00', ?, ?, 3500, 2, NULLIF(?, ''))",
            [$successAt, $status, $message],
        );
    }

    /**
     * @return list<list<string|null>> Zeilen der Datei ohne BOM und Kopfzeile
     */
    private function csvRows(string $content): array
    {
        self::assertStringStartsWith("\xEF\xBB\xBF", $content);
        $lines = array_filter(explode("\r\n", substr($content, 3)), static fn (string $l): bool => '' !== $l);
        $rows = array_map(static fn (string $line): array => str_getcsv($line, ';', '"', ''), array_values($lines));
        array_shift($rows);

        return $rows;
    }

    public function testErrorsDownloadHasBomSemicolonSortedErrorsFirstAndPageType(): void
    {
        $this->loginAdmin();
        $this->addRun('ok', '2026-12-21 08:00:00+00');
        $this->client->request('GET', '/crawl-export/international/fehler.csv?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('text/csv', (string) $this->client->getResponse()->headers->get('Content-Type'));
        self::assertStringContainsString(
            'kaiguru-demo-international-fehler-2026-12-21.csv',
            (string) $this->client->getResponse()->headers->get('Content-Disposition'),
        );

        $rows = $this->csvRows($this->streamedContent());
        self::assertCount(3, $rows);
        // Errors first, then warnings; the page type comes from site_pages (empty for a URL that is not stored there).
        self::assertSame(['international', 'https://test.invalid/p/a', 'Produkt', 'Fehler', 'Google Product Merchant Listings', 'image: Ungültige URL', '3'], $rows[0]);
        self::assertSame('Fehler', $rows[1][3]);
        self::assertSame('', $rows[1][2]);
        self::assertSame('Warnung', $rows[2][3]);
    }

    public function testPagesDownloadProtectsAgainstFormulasAndWritesBooleansAsText(): void
    {
        $this->loginAdmin();
        $this->client->request('GET', '/crawl-export/international/seiten.csv?tenant=demo');
        self::assertResponseIsSuccessful();

        $rows = $this->csvRows($this->streamedContent());
        self::assertCount(2, $rows);
        // Title of a foreign page starts with "=": Excel would run it as a formula.
        self::assertSame("'=HYPERLINK(\"http://x\")", $rows[0][7]);
        self::assertSame('ja', $rows[0][3]);
        self::assertSame('nein', $rows[1][3]);
        self::assertSame('Titel; mit Semikolon', $rows[1][7]);
    }

    public function testBrokenAndInternalLinkDownloads(): void
    {
        $this->loginAdmin();
        $this->client->request('GET', '/crawl-export/international/kaputte-links.csv?tenant=demo');
        $rows = $this->csvRows($this->streamedContent());
        self::assertSame(['international', 'https://test.invalid/p/a', 'https://tot.invalid/', '404', 'Quelle'], \array_slice($rows[0], 0, 5));

        $this->client->request('GET', '/crawl-export/international/interne-links.csv?tenant=demo');
        $rows = $this->csvRows($this->streamedContent());
        self::assertSame(['international', 'https://test.invalid/p/a', 'https://test.invalid/p/b', 'weiter'], \array_slice($rows[0], 0, 4));
    }

    public function testUnknownMarketAndKindAreRejected(): void
    {
        $this->loginAdmin();
        $this->client->request('GET', '/crawl-export/xx/fehler.csv?tenant=demo');
        self::assertResponseStatusCodeSame(400);
        $this->client->request('GET', '/crawl-export/international/geheim.csv?tenant=demo');
        self::assertResponseStatusCodeSame(400);
    }

    public function testViewerCanOpenThePageAndDownloadTheCsv(): void
    {
        // Read-only users see all analysis pages (issue #507), the export is one of them.
        $this->client->loginUser(new KaiguruUser('2', 'Viewer', 'viewer@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/crawl-export?tenant=demo');
        self::assertResponseIsSuccessful();
        $this->client->request('GET', '/crawl-export/international/fehler.csv?tenant=demo');
        self::assertResponseIsSuccessful();
    }

    public function testOverviewShowsMarketsWithDownloadsAndNoteAboutNextCrawl(): void
    {
        $this->loginAdmin();
        $this->addRun('ok', '2026-12-21 08:00:00+00');
        $this->client->request('GET', '/crawl-export?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Crawl-Export');
        self::assertSelectorTextContains('main', 'erst mit dem nächsten Crawl');
        self::assertSelectorTextContains('main', 'Markt international');
        self::assertSelectorTextContains('main', '21.12.2026');
        self::assertCount(1, $this->client->getCrawler()->filter('a[href*="/crawl-export/international/fehler.csv"]'));
        self::assertCount(1, $this->client->getCrawler()->filter('a[href*="/crawl-export/international/interne-links.csv"]'));
        self::assertSelectorNotExists('.bg-red-50');
    }

    public function testOverviewNamesAFailedRunAndKeepsTheOldStand(): void
    {
        $this->loginAdmin();
        $this->addRun('timeout', '2026-12-14 08:00:00+00', 'Timeout nach 7200s');
        $this->client->request('GET', '/crawl-export?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('.bg-red-50', 'Spider wurde nach der Höchstdauer abgebrochen');
        self::assertSelectorTextContains('.bg-red-50', 'Timeout nach 7200s');
        self::assertSelectorTextContains('.bg-red-50', '14.12.2026');
        // The downloads stay available, they come from the last working run.
        self::assertCount(1, $this->client->getCrawler()->filter('a[href*="/crawl-export/international/fehler.csv"]'));
    }

    public function testFailedRunWithoutPagesDoesNotClaimThatOldDataIsShown(): void
    {
        $this->loginAdmin();
        $this->addRun('no_sitemap', '2026-12-14 08:00:00+00', 'Sitemap nicht ladbar: HTTPStatusError');
        $this->db->executeStatement("DELETE FROM demo.site_pages WHERE sales_channel = 'international'");
        $this->client->request('GET', '/crawl-export?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('.bg-red-50', 'Sitemap des Shops war nicht ladbar');
        self::assertSelectorTextNotContains('.bg-red-50', 'stammen vom');
        self::assertSelectorTextContains('.bg-red-50', 'Seiten dieses Marktes sind leer');
        self::assertCount(0, $this->client->getCrawler()->filter('a[href*="/crawl-export/international/"]'));
    }

    public function testMarketWithoutAnyDataShowsEmptyStateInsteadOfDownloads(): void
    {
        $this->loginAdmin();
        $this->db->executeStatement("DELETE FROM demo.site_pages WHERE sales_channel = 'international'");
        $this->client->request('GET', '/crawl-export?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertCount(0, $this->client->getCrawler()->filter('a[href*="/crawl-export/international/"]'));
        self::assertSelectorTextContains('main', 'Noch kein erfolgreicher Spider-Lauf');
    }

    public function testStructuredDataPageListsMostCommonMessagesAndLinksToExport(): void
    {
        $this->loginAdmin();
        $this->client->request('GET', '/structured-data?tenant=demo&sales_channel=international');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('main', 'Häufigste Meldungen');
        self::assertSelectorTextContains('main', 'image: Ungültige URL');
        self::assertCount(1, $this->client->getCrawler()->filter('main a[href*="/crawl-export"]'));

        $top = static::getContainer()->get(CrawlExportRepository::class)->topIssues('demo', 'international');
        // Two pages have the image error (3 + 1 occurrences), one page the warning: errors first.
        self::assertSame('Fehler', $top[0]['severity']);
        self::assertSame(2, $top[0]['pages']);
        self::assertSame(4, $top[0]['occurrences']);
        self::assertSame('Warnung', $top[1]['severity']);
    }

    public function testCountsCountPagesWithErrorsAndWarningsSeparately(): void
    {
        $counts = static::getContainer()->get(CrawlExportRepository::class)->counts('demo')['international'];

        self::assertSame(2, $counts['pages']);
        self::assertSame(2, $counts['pages_with_errors']);
        self::assertSame(1, $counts['pages_with_warnings']);
        self::assertSame(1, $counts['broken_links']);
    }

    public function testCsvCellProtectsEveryFormulaStartButLeavesNormalTextAlone(): void
    {
        foreach (['=1+1', '+49', '-5', '@SUM(A1)', "\tTab", "\rCR"] as $dangerous) {
            self::assertSame("'".$dangerous, CrawlExportCsv::cell($dangerous));
        }
        self::assertSame('Stahl - Pflege', CrawlExportCsv::cell('Stahl - Pflege'));
        self::assertSame('', CrawlExportCsv::cell(null));
        self::assertSame('0', CrawlExportCsv::cell(0));
    }

    /**
     * Wie in Produktion: die App läuft dort als cf_review. Die neuen Tabellen brauchen für diese Rolle ein SELECT
     * (Migration z21), sonst wäre die Seite im Betrieb leer oder liefe in einen Fehler, in DDEV und CI fiele es nicht auf.
     */
    public function testRepositoryReadsAllTablesAsTheLeastPrivilegeAppRole(): void
    {
        try {
            $appConnection = DriverManager::getConnection([...$this->db->getParams(), 'user' => 'cf_review', 'password' => 'local_only']);
            $appConnection->executeQuery('SELECT 1');
        } catch (\Throwable) {
            self::markTestSkipped('Kein Login als cf_review mit dem Passwort aus tools/schema_laden.sh möglich.');
        }

        // A missing privilege throws (permission denied), so reaching the end of each call is the assertion.
        $repository = new CrawlExportRepository($appConnection);
        $repository->runs('demo');
        $repository->counts('demo');
        $repository->topIssues('demo', 'de');
        self::addToAssertionCount(3);
        foreach (CrawlExportRepository::kinds() as $kind) {
            // Reading the first row is enough: privileges are checked when the statement is planned.
            foreach ($repository->rows('demo', 'de', $kind) as $_) {
                break;
            }
            self::addToAssertionCount(1);
        }
    }

    /**
     * Inhalt einer StreamedResponse: der Test-Client schreibt sie selbst aus und hält den Text in der internen Antwort.
     */
    private function streamedContent(): string
    {
        return $this->client->getInternalResponse()->getContent();
    }
}
