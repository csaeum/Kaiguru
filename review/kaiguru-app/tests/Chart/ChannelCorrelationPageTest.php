<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\ChannelChartRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Kanal-Korrelation: Tabelle je URL gegen das echte Schema und die Seite selbst.
 */
final class ChannelCorrelationPageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo.gsc_page_metrics WHERE url LIKE 'https://test.invalid/%'");
        $this->db->executeStatement("DELETE FROM demo.matomo_page_metrics WHERE url LIKE 'https://test.invalid/%'");
        $this->seed('https://test.invalid/a', 'de', 10, 3.0, 40);
        $this->seed('https://test.invalid/b%c', 'de', 25, 8.0, null);
        $this->seed('https://test.invalid/x', 'at', 5, 2.0, 7);
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function seed(string $url, string $channel, int $clicks, float $position, ?int $visits): void
    {
        $this->db->executeStatement(
            'INSERT INTO demo.gsc_page_metrics (sales_channel, url, date, impressions, clicks, ctr, avg_position)
             VALUES (?, ?, current_date - 1, 100, ?, 0.1, ?)',
            [$channel, $url, $clicks, $position],
        );
        if (null !== $visits) {
            $this->db->executeStatement(
                'INSERT INTO demo.matomo_page_metrics (sales_channel, url, date, visits) VALUES (?, ?, current_date - 1, ?)',
                [$channel, $url, $visits],
            );
        }
    }

    public function testUrlTableIsSortedByClicksAndFilteredByChannel(): void
    {
        $rows = static::getContainer()->get(ChannelChartRepository::class)->urlTable('demo', 'de', 'test.invalid');

        self::assertSame(['https://test.invalid/b%c', 'https://test.invalid/a'], array_column($rows, 'url'));
        self::assertSame(25, $rows[0]['clicks']);
        self::assertNull($rows[0]['visits']);
        self::assertSame(40, $rows[1]['visits']);
        self::assertNull($rows[1]['improvement']);
    }

    public function testSearchTreatsPercentSignAsPlainText(): void
    {
        $rows = static::getContainer()->get(ChannelChartRepository::class)->urlTable('demo', 'de', 'b%c');

        self::assertSame(['https://test.invalid/b%c'], array_column($rows, 'url'));
    }

    public function testPageRendersTableForAdmin(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/kanal-korrelation?tenant=demo&sales_channel=de&q=test.invalid');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Kanal-Korrelation');
        self::assertSelectorTextContains('table', 'https://test.invalid/a');
    }
}
