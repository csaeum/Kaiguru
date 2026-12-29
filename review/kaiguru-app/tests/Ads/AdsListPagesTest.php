<?php

declare(strict_types=1);

namespace App\Tests\Ads;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Google-Ads-Listen (Kampagnen, Keywords, Overlap) gegen das echte Schema.
 */
final class AdsListPagesTest extends WebTestCase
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
        foreach (['google_ads_keywords', 'google_ads_campaigns', 'google_ads_campaign_geo', 'dataforseo_keywords'] as $table) {
            $this->db->executeStatement('DELETE FROM demo.'.$table);
        }
        $this->db->executeStatement("INSERT INTO demo.google_ads_campaign_geo (campaign_id, campaign_name, sales_channel) VALUES (1, 'Stahl DE', 'de'), (2, 'Stahl AT', 'at')");
        $this->db->executeStatement("INSERT INTO demo.google_ads_campaigns (sales_channel, campaign_id, campaign_name, status, channel_type, impressions, clicks, cost, conversions, conversions_value, date) VALUES
            ('de', 1, 'Stahl DE', 'ENABLED', 'SEARCH', 1000, 50, 100.00, 4, 400.00, CURRENT_DATE - 1),
            ('de', 1, 'Stahl DE', 'ENABLED', 'SEARCH', 1000, 50, 100.00, 0, 0, CURRENT_DATE - 60),
            ('at', 2, 'Stahl AT', 'PAUSED', 'SEARCH', 10, 1, 5.00, 0, 0, CURRENT_DATE - 1)");
        $this->db->executeStatement("INSERT INTO demo.google_ads_keywords (sales_channel, campaign_id, ad_group_id, criterion_id, keyword_text, match_type, impressions, clicks, cost, conversions, conversions_value, quality_score, date) VALUES
            ('de', 1, 1, 1, 'Stahlpflege', 'EXACT', 500, 30, 60.00, 3, 300, 8, CURRENT_DATE - 1),
            ('de', 1, 1, 2, 'walstahl', 'BROAD', 10, 1, 2.00, 0, 0, NULL, CURRENT_DATE - 1)");
        // dlt adds its bookkeeping columns only where it created the table (not on a fresh migration bootstrap).
        $dlt = (bool) $this->db->fetchOne("SELECT 1 FROM information_schema.columns WHERE table_schema = 'demo' AND table_name = 'dataforseo_keywords' AND column_name = '_dlt_load_id'");
        $this->db->executeStatement($dlt
            ? "INSERT INTO demo.dataforseo_keywords (keyword, sales_channel, url, position, date, _dlt_load_id, _dlt_id) VALUES ('stahlpflege', 'de', 'https://x.test/pflege', 3, CURRENT_DATE, 'test', 'test')"
            : "INSERT INTO demo.dataforseo_keywords (keyword, sales_channel, url, position, date) VALUES ('stahlpflege', 'de', 'https://x.test/pflege', 3, CURRENT_DATE)");
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testCampaignsShowSumsCpaAndRoas(): void
    {
        $crawler = $this->client->request('GET', '/google-ads/kampagnen?tenant=demo&days=30');

        self::assertResponseIsSuccessful();
        $row = $crawler->filter('tbody tr')->first()->text();
        self::assertStringContainsString('Stahl DE', $row);
        self::assertStringContainsString('100,00 €', $row);
        self::assertStringContainsString('25,00 €', $row);
        self::assertStringContainsString('4,00', $row);
    }

    public function testCampaignPeriodAndMarketFilter(): void
    {
        $crawler = $this->client->request('GET', '/google-ads/kampagnen?tenant=demo&days=90&market=at');

        self::assertSame(1, $crawler->filter('tbody tr')->count());
        self::assertStringContainsString('Stahl AT', $crawler->filter('tbody tr')->text());

        $crawler = $this->client->request('GET', '/google-ads/kampagnen?tenant=demo&days=90&market=de');
        self::assertStringContainsString('200,00 €', $crawler->filter('tbody tr')->text());
    }

    public function testKeywordsShowMatchTypeQualityScoreAndOrganicSignal(): void
    {
        $crawler = $this->client->request('GET', '/google-ads/keywords?tenant=demo');

        self::assertResponseIsSuccessful();
        $first = $crawler->filter('tbody tr')->eq(0)->text();
        self::assertStringContainsString('Stahlpflege', $first);
        self::assertStringContainsString('EXACT', $first);
        self::assertStringContainsString('Rankt organisch gut (Pos. 3,0)', $first);
        self::assertStringContainsString('Stahl DE', $first);
        self::assertStringContainsString('–', $crawler->filter('tbody tr')->eq(1)->text());
    }

    public function testOverlapListsPaidCostAgainstOrganicPosition(): void
    {
        $crawler = $this->client->request('GET', '/google-ads/overlap?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('60,00 €', $crawler->filter('tbody tr')->first()->text());
        self::assertStringContainsString('Organische Lücke', $crawler->filter('tbody')->text());
    }

    public function testUnknownPeriodOrMarketAreRefusedAndViewerCanRead(): void
    {
        $this->client->request('GET', '/google-ads/kampagnen?tenant=demo&days=5');
        self::assertResponseStatusCodeSame(400);
        $this->client->request('GET', '/google-ads/keywords?tenant=demo&market=xx');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/google-ads/overlap?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
