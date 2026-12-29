<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\AdsChartRepository;
use App\Chart\Period;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Google-Ads-Seite: Abfragen gegen das echte Schema und die Seite selbst.
 */
final class AdsPageTest extends WebTestCase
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
        $this->db->executeStatement('DELETE FROM demo.google_ads_campaigns WHERE campaign_id IN (990001, 990002)');
        foreach ([[990001, 'Testkampagne A', 30.0, 3.0], [990002, 'Testkampagne B', 10.0, 0.0]] as [$id, $name, $cost, $conv]) {
            $this->db->executeStatement(
                "INSERT INTO demo.google_ads_campaigns (sales_channel, campaign_id, campaign_name, status, channel_type, impressions, clicks, cost, conversions, conversions_value, date)
                 VALUES ('de', ?, ?, 'ENABLED', 'SEARCH', 100, 10, ?, ?, 0, current_date - 1)",
                [$id, $name, $cost, $conv],
            );
        }
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testCpaIsEmptyWithoutConversionsAndTopCampaignsAreByCost(): void
    {
        $repo = static::getContainer()->get(AdsChartRepository::class);

        $mine = array_values(array_filter($repo->topCampaigns('demo', Period::lastDays(90), 500), static fn (array $r): bool => str_starts_with($r['name'], 'Testkampagne')));
        self::assertSame(['Testkampagne A', 'Testkampagne B'], array_column($mine, 'name'));
        self::assertSame(10.0, $mine[0]['cpa']);
        self::assertNull($mine[1]['cpa']);

        $day = array_values(array_filter($repo->daily('demo', 'de', Period::lastDays(90)), static fn (array $r): bool => $r['d'] === (new \DateTimeImmutable('-1 day'))->format('Y-m-d')));
        self::assertEqualsWithDelta(40 / 3, $day[0]['cpa'], 0.01);
    }

    public function testPageRendersForAdminAndIsReadableForViewer(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $crawler = $this->client->request('GET', '/google-ads?tenant=demo');
        self::assertResponseIsSuccessful();
        self::assertStringContainsString('Testkampagne A', $crawler->filter('main')->text());

        $this->client->request('GET', '/google-ads?tenant=demo&sales_channel=all');
        self::assertResponseIsSuccessful();
        $this->client->request('GET', '/google-ads?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/google-ads?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
