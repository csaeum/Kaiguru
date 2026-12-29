<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\ContentClusterRepository;
use App\Chart\Period;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Content-Cluster: mehrere URLs je Suchanfrage mit Seitentyp und Klicktiefe aus site_pages.
 */
final class ContentClusterPageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo.gsc_page_queries WHERE url LIKE 'https://test.invalid/%'");
        $this->db->executeStatement("DELETE FROM demo.site_pages WHERE url LIKE 'https://test.invalid/%'");
        foreach (['kat' => ['Kategorie', 1, 300], 'prod' => ['Produkt', 3, 200]] as $path => [$type, $depth, $imp]) {
            $this->db->executeStatement(
                "INSERT INTO demo.site_pages (sales_channel, url, page_type, crawl_depth) VALUES ('de', ?, ?, ?)",
                ['https://test.invalid/'.$path, $type, $depth],
            );
            $this->db->executeStatement(
                "INSERT INTO demo.gsc_page_queries (sales_channel, url, query, date, impressions, clicks, ctr, avg_position)
                 VALUES ('de', ?, 'cluster-test-xyz', current_date - 2, ?, 5, 0.02, 7)",
                ['https://test.invalid/'.$path, $imp],
            );
        }
        // Known to Google, not reached by the spider.
        $this->db->executeStatement(
            "INSERT INTO demo.gsc_page_queries (sales_channel, url, query, date, impressions, clicks, ctr, avg_position)
             VALUES ('de', 'https://test.invalid/alt', 'cluster-test-xyz', current_date - 2, 10, 0, 0, 20)",
        );
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testClusterCarriesPageTypeAndDepth(): void
    {
        $clusters = static::getContainer()->get(ContentClusterRepository::class)->clusters('demo', 'de', Period::lastDays(30), 500);
        $mine = array_values(array_filter($clusters, static fn (array $c): bool => 'cluster-test-xyz' === $c['query']));

        self::assertCount(1, $mine);
        self::assertSame(['Kategorie' => 1, 'Produkt' => 1, ContentClusterRepository::NOT_CRAWLED => 1], $mine[0]['types']);
        self::assertSame('https://test.invalid/kat', $mine[0]['urls'][0]['url']);
        self::assertSame(1, $mine[0]['urls'][0]['crawl_depth']);
        self::assertNull($mine[0]['urls'][2]['crawl_depth']);
        self::assertStringContainsString('Kategorieseite', $mine[0]['hint']);
    }

    public function testHintWithoutCategory(): void
    {
        self::assertStringContainsString('anlegen', ContentClusterRepository::hint(['Produkt' => 2]));
        self::assertStringContainsString('Top-URL', ContentClusterRepository::hint(['Blog-Beitrag' => 1, 'Produkt' => 1]));
    }

    public function testPageRendersForAdminAndIsReadableForViewer(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/content-cluster?tenant=demo&range=90');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Content-Cluster');
        self::assertSelectorTextContains('main', 'cluster-test-xyz');

        $this->client->request('GET', '/content-cluster?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/content-cluster?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
