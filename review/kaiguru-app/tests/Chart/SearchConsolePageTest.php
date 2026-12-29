<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\Period;
use App\Chart\SearchConsoleChartRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Search-Console-Seite: Aggregation gegen das echte Schema und die Seite selbst.
 */
final class SearchConsolePageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo.gsc_page_queries WHERE url LIKE 'https://test.invalid/%'");
        foreach (['a' => 4, 'b' => 6] as $path => $clicks) {
            $this->db->executeStatement(
                "INSERT INTO demo.gsc_page_metrics (sales_channel, url, date, impressions, clicks, ctr, avg_position)
                 VALUES ('de', ?, current_date - 2, 100, ?, ?, ?)",
                ['https://test.invalid/'.$path, $clicks, $clicks / 100, $clicks],
            );
            $this->db->executeStatement(
                "INSERT INTO demo.gsc_page_queries (sales_channel, url, query, date, impressions, clicks, ctr, avg_position)
                 VALUES ('de', ?, 'test-query-xyz', current_date - 2, 100, ?, 0.05, ?)",
                ['https://test.invalid/'.$path, $clicks, $clicks],
            );
        }
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testDailySumsClicksAndAveragesCtr(): void
    {
        $rows = static::getContainer()->get(SearchConsoleChartRepository::class)->daily('demo', 'de', Period::lastDays(90));
        $day = array_values(array_filter($rows, static fn (array $r): bool => $r['d'] === (new \DateTimeImmutable('-2 days'))->format('Y-m-d')));

        self::assertCount(1, $day);
        self::assertGreaterThanOrEqual(10.0, $day[0]['clicks']);
        self::assertGreaterThanOrEqual(200.0, $day[0]['impressions']);
    }

    public function testTopQueriesAreSortedByClicks(): void
    {
        $rows = static::getContainer()->get(SearchConsoleChartRepository::class)->topQueries('demo', 'de', Period::lastDays(90), 500);
        $mine = array_values(array_filter($rows, static fn (array $r): bool => 'test-query-xyz' === $r['query']));

        self::assertCount(2, $mine);
        self::assertSame(6, $mine[0]['clicks']);
        self::assertSame('https://test.invalid/b', $mine[0]['url']);
    }

    public function testBingDataIsAggregatedAndRendered(): void
    {
        $this->db->executeStatement("DELETE FROM demo.bing_daily WHERE sales_channel = 'ch' AND date >= current_date - 5");
        $this->db->executeStatement("INSERT INTO demo.bing_daily (sales_channel, date, clicks, impressions) VALUES ('ch', current_date - 2, 3, 60)");
        $this->db->executeStatement("INSERT INTO demo.bing_queries (sales_channel, date, query, clicks, impressions, avg_impression_position, avg_click_position) VALUES ('ch', current_date - 2, 'bing-test-query', 3, 60, 4, NULL)");
        $this->db->executeStatement("INSERT INTO demo.bing_pages (sales_channel, date, url, clicks, impressions, avg_impression_position, avg_click_position) VALUES ('ch', current_date - 2, 'https://test.invalid/bing', 3, 60, 4, NULL)");

        $period = Period::lastDays(90);
        $repo = static::getContainer()->get(SearchConsoleChartRepository::class);
        $day = $repo->bingDaily('demo', 'ch', $period);
        self::assertCount(1, $day);
        self::assertSame(3.0, $day[0]['clicks']);
        self::assertEqualsWithDelta(0.05, $day[0]['ctr'], 0.0001);
        self::assertEqualsWithDelta(4.0, $day[0]['position'], 0.0001);
        self::assertSame('bing-test-query', $repo->bingTopQueries('demo', 'ch', $period)[0]['query']);
        self::assertSame('https://test.invalid/bing', $repo->bingTopPages('demo', 'ch', $period)[0]['url']);

        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/search-console?tenant=demo&sales_channel=ch&source=bing');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('main', 'bing-test-query');
        self::assertSelectorTextContains('main', 'https://test.invalid/bing');

        $this->client->request('GET', '/search-console?tenant=demo&source=yahoo');
        self::assertResponseStatusCodeSame(400);
    }

    public function testPageRendersForAdminAndIsReadableForViewer(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/search-console?tenant=demo');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Search Console');

        $this->client->request('GET', '/search-console?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);

        $crawler = $this->client->request('GET', '/search-console?tenant=demo&from=2026-01-01&to=2026-01-31');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('main', '01.01.2026 bis 31.01.2026');
        self::assertSame('2026-01-01', $crawler->filter('#period-from')->attr('value'));
        $this->client->request('GET', '/search-console?tenant=demo&range=45');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/search-console?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
