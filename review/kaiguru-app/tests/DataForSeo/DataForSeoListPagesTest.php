<?php

declare(strict_types=1);

namespace App\Tests\DataForSeo;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * DataForSEO-Listen (Keywords, KI, Lücken, Backlinks, verlorene Links, Ideen) gegen das echte Schema.
 */
final class DataForSeoListPagesTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;
    private int $competitorId;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        // Children before parents because of the foreign keys.
        foreach (['dataforseo_keyword_gaps', 'dataforseo_competitor_keywords', 'dataforseo_competitor_keywords_potential', 'dataforseo_backlinks_summary', 'dataforseo_competitor_sources', 'dataforseo_keywords', 'dataforseo_keywords_potential', 'dataforseo_ai_citations', 'dataforseo_ai_citation_items', 'dataforseo_backlinks_lost', 'dataforseo_keyword_ideas'] as $table) {
            $this->db->executeStatement('DELETE FROM demo.'.$table);
        }
        $this->competitorId = (int) $this->db->fetchOne("INSERT INTO demo.dataforseo_competitor_sources (sales_channel, competitor, base_url, keyword_limit, status) VALUES ('de', 'Stahlhaus', 'https://stahlhaus.test', 20, 'confirmed') RETURNING id");
        // dlt adds its bookkeeping columns only where it created the table (not on a fresh migration bootstrap).
        $dlt = (bool) $this->db->fetchOne("SELECT 1 FROM information_schema.columns WHERE table_schema = 'demo' AND table_name = 'dataforseo_keywords' AND column_name = '_dlt_load_id'");
        $dltCols = $dlt ? ', _dlt_load_id, _dlt_id' : '';
        $rows = [
            ['stahlpflege', 'de', 'https://x.test/pflege', 4, 1000, 0.55, 6, 'true', 'a'],
            ['stahlpflege', 'at', 'https://x.test/at/pflege', 9, 400, 0.50, null, 'false', 'b'],
            ['titan', 'de', 'https://x.test/titan', 20, 90, null, null, 'false', 'c'],
        ];
        foreach ($rows as [$kw, $ch, $url, $pos, $vol, $cpc, $prev, $up, $id]) {
            $this->db->executeStatement(
                "INSERT INTO demo.dataforseo_keywords (keyword, sales_channel, url, position, search_volume, cpc, previous_position, is_up, date{$dltCols}) VALUES (?, ?, ?, ?, ?, ?, ?, {$up}, CURRENT_DATE".($dlt ? ", 't', '{$id}'" : '').')',
                [$kw, $ch, $url, $pos, $vol, $cpc, $prev],
            );
        }
        $this->db->executeStatement("INSERT INTO demo.dataforseo_keywords_potential (sales_channel, keyword, search_volume, position, date) VALUES ('de', 'walstahl', 5000, 40, CURRENT_DATE)");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_competitor_keywords (competitor_id, keyword, url, position, search_volume) VALUES ({$this->competitorId}, 'stahlpflege', 'https://stahlhaus.test/p', 2, 1000), ({$this->competitorId}, 'rindsstahl', 'https://stahlhaus.test/r', 1, 300)");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_ai_citations (sales_channel, keyword, date, ai_overview_present, cited, competitor_domains_cited) VALUES ('de', 'stahlpflege', CURRENT_DATE, true, false, '{stahlhaus.test,\"b c.test\"}'), ('de', 'titan', CURRENT_DATE, false, false, NULL)");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_ai_citation_items (sales_channel, keyword, date, item_index, model_name, question, answer, sources) VALUES ('de', 'stahlpflege', CURRENT_DATE, 0, 'google_ai_overview', 'Wie pflege ich Stahl?', 'Mit Fett.', '{quelle.test}')");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_keyword_gaps (sales_channel, keyword, competitor_id, competitor_position, search_volume) VALUES ('de', 'rindsstahl', {$this->competitorId}, 1, 300), ('de', 'ziegenstahl', {$this->competitorId}, 35, 800)");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_backlinks_summary (domain, sales_channel, rank, backlinks, referring_domains, referring_domains_nofollow) VALUES ('example.de', 'de', 300, 920, 29, 9)");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_backlinks_lost (domain, sales_channel, domain_from, url_from, anchor, dofollow, domain_from_rank) VALUES ('example.de', 'de', 'verlust.test', 'https://verlust.test/a', 'Stahl', true, 500)");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_keyword_ideas (sales_channel, keyword, idea_method, seed_source, seed_keyword, search_volume) VALUES ('de', 'stahlpflege schuhe', 'closely_variants', 'top_keyword', 'stahlpflege', 700)");
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testOwnKeywordsStayTogetherAcrossMarketsAndShowBadges(): void
    {
        $crawler = $this->client->request('GET', '/dataforseo/keywords?tenant=demo');

        self::assertResponseIsSuccessful();
        $rows = $crawler->filter('tbody tr');
        self::assertStringContainsString('stahlpflege', $rows->eq(0)->text());
        self::assertStringContainsString('stahlpflege', $rows->eq(1)->text());
        self::assertStringContainsString('↑ von 6', $rows->eq(0)->text());
        self::assertStringContainsString('KI', $rows->eq(0)->text());
        self::assertStringContainsString('1', $rows->eq(0)->filter('td')->eq(8)->text());
    }

    public function testPotentialAndCompetitorViews(): void
    {
        $crawler = $this->client->request('GET', '/dataforseo/keywords?tenant=demo&basis=potential');
        self::assertStringContainsString('walstahl', $crawler->filter('tbody')->text());
        self::assertStringNotContainsString('titan', $crawler->filter('tbody')->text());

        $crawler = $this->client->request('GET', '/dataforseo/keywords?tenant=demo&source=competitor');
        $rows = $crawler->filter('tbody tr');
        self::assertCount(2, $rows);
        self::assertStringContainsString('stahlpflege', $rows->eq(0)->text());
        self::assertStringContainsString('ja', $rows->eq(0)->text());
        self::assertStringContainsString('–', $rows->eq(1)->filter('td')->last()->text());
    }

    public function testKeywordDetailShowsOwnAndCompetitorHits(): void
    {
        $crawler = $this->client->request('GET', '/dataforseo/keywords/detail?tenant=demo&keyword=Stahlpflege');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('Stahlhaus', $crawler->text());
        self::assertCount(2, $crawler->filter('table')->first()->filter('tbody tr'));

        $this->client->request('GET', '/dataforseo/keywords/detail?tenant=demo');
        self::assertResponseStatusCodeSame(404);
    }

    public function testAiListOnlyShowsKeywordsWithAnAnswerAndDetailParsesArrays(): void
    {
        $crawler = $this->client->request('GET', '/dataforseo/ki?tenant=demo');
        self::assertCount(1, $crawler->filter('tbody tr'));
        self::assertStringContainsString('stahlpflege', $crawler->filter('tbody')->text());

        $crawler = $this->client->request('GET', '/dataforseo/ki/detail?tenant=demo&keyword=stahlpflege&sales_channel=de');
        self::assertResponseIsSuccessful();
        self::assertStringContainsString('Wie pflege ich Stahl?', $crawler->text());
        self::assertStringContainsString('quelle.test', $crawler->text());
        self::assertStringContainsString('b c.test', $crawler->text());

        $this->client->request('GET', '/dataforseo/ki/detail?tenant=demo&keyword=x');
        self::assertResponseStatusCodeSame(404);
    }

    public function testGapsRespectThePositionBand(): void
    {
        $crawler = $this->client->request('GET', '/dataforseo/luecken?tenant=demo');
        self::assertStringContainsString('rindsstahl', $crawler->filter('tbody')->text());
        self::assertStringNotContainsString('ziegenstahl', $crawler->filter('tbody')->text());

        $crawler = $this->client->request('GET', '/dataforseo/luecken?tenant=demo&band=all');
        self::assertCount(2, $crawler->filter('tbody tr'));
    }

    public function testBacklinksLostAndIdeasPages(): void
    {
        $crawler = $this->client->request('GET', '/dataforseo/backlinks?tenant=demo');
        self::assertStringContainsString('example.de', $crawler->filter('tbody')->text());
        self::assertStringContainsString('20', $crawler->filter('tbody tr')->first()->text());

        $crawler = $this->client->request('GET', '/dataforseo/verlorene-links?tenant=demo');
        self::assertStringContainsString('verlust.test', $crawler->filter('tbody')->text());

        $crawler = $this->client->request('GET', '/dataforseo/ideen?tenant=demo');
        self::assertStringContainsString('stahlpflege schuhe', $crawler->filter('tbody')->text());
        self::assertStringContainsString('Eng verwandt', $crawler->filter('tbody')->text());
    }

    public function testInvalidParametersAreRefusedAndViewerCanRead(): void
    {
        $this->client->request('GET', '/dataforseo/keywords?tenant=demo&sort=drop');
        self::assertResponseStatusCodeSame(400);
        $this->client->request('GET', '/dataforseo/luecken?tenant=demo&limit=7');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['viewer']));
        foreach (['keywords', 'ki', 'luecken', 'backlinks', 'verlorene-links', 'ideen'] as $path) {
            $this->client->request('GET', '/dataforseo/'.$path.'?tenant=demo');
            self::assertResponseIsSuccessful($path);
        }
    }
}
