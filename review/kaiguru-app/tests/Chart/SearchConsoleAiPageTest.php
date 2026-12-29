<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\Period;
use App\Chart\SearchConsoleAiRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Search Console, KI-Daten (Issue #215): Aggregation gegen das echte Schema und die Seite selbst.
 *
 * Alle Testzeilen liegen im Markt „ch“ (heute ohne KI-Daten) und werden mit dem Rollback der Transaktion entfernt.
 */
final class SearchConsoleAiPageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo.gsc_ai_page_metrics WHERE sales_channel = 'ch'");
        $this->db->executeStatement("DELETE FROM demo.gsc_page_metrics WHERE sales_channel = 'ch' AND date >= current_date - 10");

        // Day -2: url a with two devices (3 clicks, 30 impressions) and url b (0 clicks, 5 impressions), web for both.
        $this->ai(-2, 'a', 'MOBILE', 2, 20);
        $this->ai(-2, 'a', 'DESKTOP', 1, 10);
        $this->ai(-2, 'b', 'MOBILE', 0, 5);
        $this->web(-2, 'a', 10, 100);
        $this->web(-2, 'b', 4, 50);
        // Day -3: web only. Day -4: AI only, url c has no web row at all.
        $this->web(-3, 'a', 8, 80);
        $this->ai(-4, 'c', 'MOBILE', 1, 4);
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function ai(int $dayOffset, string $path, string $device, int $clicks, int $impressions): void
    {
        $this->db->executeStatement(
            "INSERT INTO demo.gsc_ai_page_metrics (sales_channel, date, url, country, device, impressions, clicks, ctr)
             VALUES ('ch', current_date + ?::int, ?, 'che', ?, ?, ?, 0.1)",
            [$dayOffset, 'https://test.invalid/ai-'.$path, $device, $impressions, $clicks],
        );
    }

    private function web(int $dayOffset, string $path, int $clicks, int $impressions): void
    {
        $this->db->executeStatement(
            "INSERT INTO demo.gsc_page_metrics (sales_channel, url, date, impressions, clicks, ctr, avg_position)
             VALUES ('ch', ?, current_date + ?::int, ?, ?, 0.1, 5)",
            ['https://test.invalid/ai-'.$path, $dayOffset, $impressions, $clicks],
        );
    }

    private function admin(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
    }

    public function testDailyKeepsMissingSidesAsNull(): void
    {
        $rows = static::getContainer()->get(SearchConsoleAiRepository::class)->daily('demo', 'ch', Period::lastDays(30));
        $byDay = array_column($rows, null, 'd');
        $day = static fn (int $offset): string => (new \DateTimeImmutable($offset.' days'))->format('Y-m-d');

        self::assertCount(3, $rows);
        self::assertSame(
            ['web_clicks' => 14.0, 'web_impressions' => 150.0, 'ai_clicks' => 3.0, 'ai_impressions' => 35.0],
            array_diff_key($byDay[$day(-2)], ['d' => 1]),
        );
        self::assertNull($byDay[$day(-3)]['ai_impressions']);
        self::assertSame(80.0, $byDay[$day(-3)]['web_impressions']);
        self::assertNull($byDay[$day(-4)]['web_impressions']);
        self::assertSame(4.0, $byDay[$day(-4)]['ai_impressions']);
        self::assertSame($day(-4), $rows[0]['d']);
    }

    public function testTopPagesSortedByAiImpressionsWithWebOfTheSamePage(): void
    {
        $rows = static::getContainer()->get(SearchConsoleAiRepository::class)->topPages('demo', 'ch', Period::lastDays(30));

        self::assertSame(['ai-a', 'ai-b', 'ai-c'], array_map(static fn (array $r): string => basename($r['url']), $rows));
        self::assertSame([3, 30, 180], [$rows[0]['clicks'], $rows[0]['impressions'], $rows[0]['web_impressions']]);
        self::assertSame(50, $rows[1]['web_impressions']);
        self::assertNull($rows[2]['web_impressions']);
    }

    public function testTopPagesRespectLimit(): void
    {
        $rows = static::getContainer()->get(SearchConsoleAiRepository::class)->topPages('demo', 'ch', Period::lastDays(30), 2);

        self::assertCount(2, $rows);
    }

    public function testPageShowsNumbersAndPages(): void
    {
        $this->admin();
        $this->client->request('GET', '/search-console/ki?tenant=demo&sales_channel=ch');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Search Console: KI');
        self::assertSelectorTextContains('main', 'https://test.invalid/ai-a');
        // 39 AI impressions and 4 AI clicks on the days with AI rows (-2 and -4), web on those days: 150 (day -3 is left out).
        self::assertSelectorTextContains('main', '26,0 %');
        self::assertSelectorTextContains('main', '10,3 %');
        self::assertSelectorTextContains('main', 'Google KI');
    }

    public function testPageWithoutAiDataShowsHint(): void
    {
        $this->admin();
        $this->db->executeStatement("DELETE FROM demo.gsc_ai_page_metrics WHERE sales_channel = 'international'");
        $this->client->request('GET', '/search-console/ki?tenant=demo&sales_channel=international');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('main', 'keine KI-Daten');
    }

    public function testSearchConsolePageLinksToAiPage(): void
    {
        $this->admin();
        $crawler = $this->client->request('GET', '/search-console?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertCount(1, $crawler->filter('a[href*="/search-console/ki"]:contains("Google KI")'));
    }

    public function testUnknownMarketAndPeriodAreRejectedAndViewerCanRead(): void
    {
        $this->admin();
        $this->client->request('GET', '/search-console/ki?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);

        $this->client->request('GET', '/search-console/ki?tenant=demo&range=45');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/search-console/ki?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
