<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\ShopwareChartRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Shopware-Seite: Summen je Markt gegen das echte Schema und die Seite selbst.
 */
final class ShopwarePageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo.shopware_pages WHERE sales_channel = 'testmarkt'");
        foreach ([[true, 3, 100.5, 4], [true, 2, 50.0, 2], [false, 99, 999.0, 99]] as $i => [$active, $orders, $revenue, $quantity]) {
            $this->db->executeStatement(
                "INSERT INTO demo.shopware_pages (sales_channel, page_product_id, name, url, active, orders, quantity_sold, revenue_gross)
                 VALUES ('testmarkt', ?, 'Testprodukt', ?, ?, ?, ?, ?)",
                ['p'.$i, 'https://test.invalid/p'.$i, $active ? 1 : 0, $orders, $quantity, $revenue],
            );
        }
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testOnlyActivePagesAreSummedPerChannel(): void
    {
        $rows = static::getContainer()->get(ShopwareChartRepository::class)->salesByChannel('demo');
        $mine = array_values(array_filter($rows, static fn (array $r): bool => 'testmarkt' === $r['channel']));

        self::assertCount(1, $mine);
        self::assertSame(2, $mine[0]['products']);
        self::assertSame(5, $mine[0]['orders']);
        self::assertSame(150.5, $mine[0]['revenue']);
        self::assertSame(6, $mine[0]['quantity']);
    }

    public function testPageRendersForAdminAndIsReadableForViewer(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $crawler = $this->client->request('GET', '/shopware?tenant=demo');
        self::assertResponseIsSuccessful();
        self::assertStringContainsString('testmarkt', $crawler->filter('main')->text());

        $this->client->request('GET', '/shopware?tenant=demo&sales_channel=testmarkt');
        self::assertResponseStatusCodeSame(400);
        $this->client->request('GET', '/shopware?tenant=demo&sales_channel=at');
        self::assertResponseIsSuccessful();
        self::assertStringNotContainsString('testmarkt', $this->client->getCrawler()->filter('main')->text());

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/shopware?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
