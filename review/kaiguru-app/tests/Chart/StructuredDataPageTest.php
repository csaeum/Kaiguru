<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\StructuredDataRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Strukturierte Daten: Abdeckung, Typen und Problemlisten gegen das echte Schema.
 */
final class StructuredDataPageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo.site_pages WHERE sales_channel = 'international'");
        $rows = [
            ['ok', 'Produkt', 200, true, 'BreadcrumbList, Product', 0, 0, 0, 0],
            ['fehler', 'Produkt', 200, true, 'Product', 2, 1, 1, 0],
            ['leer', 'Produkt', 200, true, null, null, null, null, null],
            ['weiter', 'Produkt', 301, true, null, null, null, null, null],
            ['kat', 'Kategorie', 200, true, 'CollectionPage', 0, 0, 0, 0],
        ];
        foreach ($rows as [$path, $type, $status, $indexable, $types, $errors, $warnings, $richErrors, $richWarnings]) {
            $this->db->executeStatement(
                "INSERT INTO demo.site_pages (sales_channel, url, page_type, status_code, indexable, sd_types, sd_errors, sd_warnings, sd_rich_errors, sd_rich_warnings)
                 VALUES ('international', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ['https://test.invalid/'.$path, $type, $status, $indexable, $types, $errors, $warnings, $richErrors, $richWarnings],
                [4 => \Doctrine\DBAL\ParameterType::BOOLEAN],
            );
        }
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testCoverageCountsOnlyIndexable200Pages(): void
    {
        $repo = static::getContainer()->get(StructuredDataRepository::class);
        $coverage = array_column($repo->coverage('demo', 'international'), null, 'page_type');

        self::assertSame(3, $coverage['Produkt']['pages']);
        self::assertSame(2, $coverage['Produkt']['with_data']);
        self::assertSame(1, $coverage['Produkt']['with_errors']);
        self::assertSame(1, $coverage['Produkt']['with_warnings']);
        self::assertSame(1, $coverage['Produkt']['with_rich_errors']);
        self::assertSame(1, $coverage['Kategorie']['pages']);

        $usage = $repo->typeUsage('demo', 'international');
        self::assertSame(['Product' => 2, 'BreadcrumbList' => 1], $usage['Produkt']);
    }

    public function testProblemLists(): void
    {
        $repo = static::getContainer()->get(StructuredDataRepository::class);

        $invalid = $repo->problems('demo', 'international', false);
        self::assertSame(['https://test.invalid/fehler'], array_column($invalid, 'url'));
        self::assertSame(['https://test.invalid/leer'], array_column($repo->problems('demo', 'international', true), 'url'));
    }

    public function testPageRendersForAdminAndIsReadableForViewer(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/structured-data?tenant=demo&sales_channel=international');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Strukturierte Daten');
        self::assertSelectorTextContains('main', 'https://test.invalid/fehler');
        self::assertSelectorTextContains('main', 'https://test.invalid/leer');

        $this->client->request('GET', '/structured-data?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/structured-data?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
