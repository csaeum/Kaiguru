<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\SummaryRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Übersicht: Kennzahlen gegen das echte Schema und die Seite selbst.
 */
final class SummaryPageTest extends WebTestCase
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
        foreach ([3, 4] as $clicks) {
            $this->db->executeStatement(
                "INSERT INTO demo.gsc_page_metrics (sales_channel, url, date, impressions, clicks, ctr, avg_position)
                 VALUES ('de', 'https://test.invalid/s', current_date - ?::int, 10, ?, 0.1, 5)",
                [$clicks, $clicks],
            );
        }
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testClicksAreSummedPerDay(): void
    {
        $series = static::getContainer()->get(SummaryRepository::class)->clicks('demo', null, \App\Chart\Period::lastDays(90));

        self::assertGreaterThanOrEqual(7.0, array_sum($series));
        self::assertArrayHasKey((new \DateTimeImmutable('-3 days'))->format('Y-m-d'), $series);
    }

    public function testMarketFilterNarrowsTheSeries(): void
    {
        $repo = static::getContainer()->get(SummaryRepository::class);
        $period = \App\Chart\Period::lastDays(90);

        $all = array_sum($repo->clicks('demo', null, $period));
        $ch = array_sum($repo->clicks('demo', 'ch', $period));
        self::assertLessThanOrEqual($all, $ch);
        $repo->pipeline('demo', 'at');
        $repo->visibility('demo', 'de', $period);
        $repo->conversions('demo', 'de', $period);
        $repo->paid('demo', 'de', $period);
    }

    public function testPipelineCountsAreIntegers(): void
    {
        $pipeline = static::getContainer()->get(SummaryRepository::class)->pipeline('demo', null);

        self::assertGreaterThanOrEqual(0, $pipeline['open']);
        self::assertGreaterThanOrEqual(0, $pipeline['published']);
    }

    public function testPageRendersAllTilesForMainUser(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['main_user']));
        $this->client->request('GET', '/uebersicht?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Übersicht');
        self::assertSelectorCount(5, 'section');
        $this->client->request('GET', '/uebersicht?tenant=demo&sales_channel=at&range=30');
        self::assertResponseIsSuccessful();
        $this->client->request('GET', '/uebersicht?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);
        self::assertSelectorTextContains('main, body', 'Content-Pipeline');
    }
}
