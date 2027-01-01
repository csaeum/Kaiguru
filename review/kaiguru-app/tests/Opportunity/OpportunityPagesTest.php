<?php

declare(strict_types=1);

namespace App\Tests\Opportunity;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Läuft gegen das echte Schema aus core/init, jeder Test rollt seine Daten zurück.
 */
final class OpportunityPagesTest extends WebTestCase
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
        $this->client->loginUser(new KaiguruUser('1', 'Test', null, null, ['demo'], ['main_user']));
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function opportunity(string $url, string $type = 'ctr_leak', string $locale = 'de-DE', string $status = 'new', string $keyword = 'kw'): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_seo_opportunities (tenant, locale, opportunity_type, url, keyword, status, impressions)
             VALUES ('demo', ?, ?, ?, ?, ?, 10) RETURNING id",
            [$locale, $type, $url, $keyword, $status],
        );
    }

    public function testNewOpportunitiesAreGroupedPerPageAndLocale(): void
    {
        $this->opportunity('https://a.test/x', 'ctr_leak');
        $this->opportunity('https://a.test/x', 'striking_distance', keyword: 'kw2');
        $this->opportunity('https://a.test/x', 'ctr_leak', 'de-AT');
        $this->opportunity('https://a.test/y', 'ctr_leak', status: 'ignored');

        $crawler = $this->client->request('GET', '/opportunities');

        self::assertResponseIsSuccessful();
        self::assertCount(2, $crawler->filter('tbody tr'));
        self::assertStringContainsString('CTR-Schwäche', $crawler->filter('tbody')->text());
        self::assertStringContainsString('Nahe Top-Positionen', $crawler->filter('tbody')->text());
        self::assertSame('2', $crawler->filter('h1 + span')->text());
    }

    public function testTaskButtonOpensTheFormOfItsRow(): void
    {
        $id = $this->opportunity('https://a.test/x', 'ctr_leak', keyword: 'soft leather');

        $crawler = $this->client->request('GET', '/opportunities');

        self::assertCount(1, $crawler->filter('tbody button[popovertarget="aufgabe-'.$id.'"]:not([popovertargetaction])'));
        $window = $crawler->filter('#aufgabe-'.$id.'[popover]');
        self::assertCount(1, $window->filter('form[action*="/opportunities/'.$id.'/"] button[type="submit"]'));
        self::assertStringContainsString('soft leather', $window->text());
    }

    public function testFiltersAreApplied(): void
    {
        $this->opportunity('https://a.test/x', 'ctr_leak');
        $this->opportunity('https://a.test/y', 'blog_decline', 'de-AT');
        $this->opportunity('https://a.test/z', 'ctr_leak', status: 'ignored');

        self::assertCount(1, $this->client->request('GET', '/opportunities?type=blog_decline')->filter('tbody tr'));
        self::assertCount(1, $this->client->request('GET', '/opportunities?locale=de-AT')->filter('tbody tr'));
        self::assertCount(1, $this->client->request('GET', '/opportunities?status=ignored')->filter('tbody tr'));
        self::assertCount(3, $this->client->request('GET', '/opportunities?status=all')->filter('tbody tr'));
    }

    public function testResolvedOpportunitiesOnlyShowUnderTheirFilter(): void
    {
        $this->opportunity('https://a.test/x', 'ctr_leak');
        $id = $this->opportunity('https://a.test/y', 'broken_link', status: 'resolved');
        $this->db->executeStatement('UPDATE demo_cf.cf_seo_opportunities SET resolved_at = ? WHERE id = ?', ['2026-11-15 07:00:00+00', $id]);

        self::assertCount(1, $this->client->request('GET', '/opportunities')->filter('tbody tr'));

        $crawler = $this->client->request('GET', '/opportunities?status=resolved');
        self::assertCount(1, $crawler->filter('tbody tr'));
        self::assertStringContainsString('erledigt am 15.11.2026', $crawler->filter('tbody')->text());
    }

    public function testPagesAreLimitedAndClamped(): void
    {
        for ($i = 0; $i < 51; ++$i) {
            $this->opportunity('https://a.test/'.$i);
        }

        self::assertCount(50, $this->client->request('GET', '/opportunities')->filter('tbody tr'));
        self::assertCount(1, $this->client->request('GET', '/opportunities?page=2')->filter('tbody tr'));
        self::assertCount(1, $this->client->request('GET', '/opportunities?page=999')->filter('tbody tr'));
    }

    public function testTaskAndCooldownReplaceTheIgnoreButton(): void
    {
        $this->opportunity('https://a.test/aktiv');
        $this->opportunity('https://a.test/fertig');
        $insert = "INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, url, status, updated_at) VALUES ('demo', 't', 'shopware_product', 'de-DE', ?, ?, now())";
        $this->db->executeStatement($insert, ['https://a.test/aktiv', 'creating']);
        $this->db->executeStatement($insert, ['https://a.test/fertig', 'published']);

        $crawler = $this->client->request('GET', '/opportunities');

        self::assertCount(0, $crawler->filter('tbody form'));
        self::assertStringContainsString('(creating)', $crawler->filter('tbody')->text());
        self::assertStringContainsString('Beobachtung bis', $crawler->filter('tbody')->text());
    }

    public function testListOffersTheTaskFormOnlyForFreeOpportunities(): void
    {
        $free = $this->opportunity('https://a.test/frei');
        $this->opportunity('https://a.test/aktiv');
        $this->opportunity('https://a.test/fertig');
        $insert = "INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, url, status, updated_at) VALUES ('demo', 't', 'shopware_product', 'de-DE', ?, ?, now())";
        $this->db->executeStatement($insert, ['https://a.test/aktiv', 'creating']);
        $this->db->executeStatement($insert, ['https://a.test/fertig', 'published']);

        $crawler = $this->client->request('GET', '/opportunities');

        self::assertCount(3, $crawler->filter('tbody tr'));
        self::assertCount(1, $crawler->filter('tbody [popover]'));
        self::assertCount(1, $crawler->filter('#aufgabe-'.$free.'[popover] form[action*="/opportunities/'.$free.'/accept"]'));
    }

    public function testTaskCanBeCreatedFromTheListForm(): void
    {
        $id = $this->opportunity('https://a.test/neu');

        $crawler = $this->client->request('GET', '/opportunities');
        $form = $crawler->filter('#aufgabe-'.$id.' form')->form(['title' => 'Neue Seite', 'cms_type' => 'shopware_category']);
        $this->client->submit($form);

        self::assertResponseRedirects();
        self::assertSame('Neue Seite', $this->db->fetchOne("SELECT title FROM demo_cf.cf_tasks WHERE url = 'https://a.test/neu'"));
        self::assertSame('accepted', $this->db->fetchOne('SELECT status FROM demo_cf.cf_seo_opportunities WHERE id = ?', [$id]));
    }

    public function testListFormGuessesCmsTypeAndDemandsTargetUrlForGaps(): void
    {
        $this->opportunity('https://a.test/k/stoffe');
        $gap = $this->opportunity('https://konkurrenz.test/x', 'competitor_keyword_gap');

        $crawler = $this->client->request('GET', '/opportunities?gruppe=competitor');

        self::assertCount(1, $crawler->filter('#aufgabe-'.$gap.' input[name="url"][required]'));
        self::assertSame(1, $crawler->filter('select[name="cms_type"] option[selected]')->count());
    }

    public function testIgnoreNeedsTokenAndKeepsFilters(): void
    {
        $first = $this->opportunity('https://a.test/x');
        $second = $this->opportunity('https://a.test/x', 'blog_decline');

        $this->client->request('POST', '/opportunities/'.$first.'/ignore', ['opp_ids' => (string) $first, '_token' => 'falsch']);
        self::assertResponseStatusCodeSame(403);
        self::assertSame('new', $this->db->fetchOne('SELECT status FROM demo_cf.cf_seo_opportunities WHERE id = ?', [$first]));

        $crawler = $this->client->request('GET', '/opportunities?locale=de-DE');
        $this->client->submit($crawler->filter('tbody form[action*="/ignore"]')->form());

        self::assertResponseRedirects('/opportunities?tenant=demo&gruppe=improve&locale=de-DE&status=new&page=1');
        self::assertSame(['ignored', 'ignored'], $this->db->fetchFirstColumn('SELECT status FROM demo_cf.cf_seo_opportunities WHERE id IN (?, ?)', [$first, $second]));
    }

    public function testForeignTenantParameterIsIgnored(): void
    {
        $crawler = $this->client->request('GET', '/opportunities?tenant=fremd');

        self::assertResponseIsSuccessful();
        self::assertSame('demo', $crawler->filter('input[name=tenant]')->attr('value'));
    }

    public function testUserWithoutAnyActiveTenantIsLoggedOut(): void
    {
        $this->client->loginUser(new KaiguruUser('2', 'Ohne', null, null, ['gibtsnicht'], ['main_user']));
        $this->client->request('GET', '/opportunities');

        self::assertResponseRedirects('/login');
    }

    public function testTabsSplitOpenWorkByGroup(): void
    {
        $this->opportunity('https://a.test/k/a', 'ctr_leak');
        $this->opportunity('https://a.test/k/b', 'broken_link', keyword: 'https://kaputt.test');
        $this->opportunity('https://a.test/k/b', 'orphan_page');
        $this->opportunity('https://konkurrenz.test/x', 'competitor_keyword_gap');

        $improve = $this->client->request('GET', '/opportunities');
        self::assertCount(1, $improve->filter('tbody tr'));
        self::assertStringContainsString('Seite verbessern 1', preg_replace('/\s+/', ' ', $improve->filter('nav[aria-label="Opportunity-Gruppen"]')->text()) ?? '');
        self::assertStringContainsString('Technische Fehler 1', preg_replace('/\s+/', ' ', $improve->filter('nav[aria-label="Opportunity-Gruppen"]')->text()) ?? '');
        self::assertStringContainsString('Konkurrenz 1', preg_replace('/\s+/', ' ', $improve->filter('nav[aria-label="Opportunity-Gruppen"]')->text()) ?? '');

        $technical = $this->client->request('GET', '/opportunities?gruppe=technical');
        self::assertCount(1, $technical->filter('tbody tr'));
        self::assertStringContainsString('Kaputter externer Link', $technical->filter('tbody')->text());
        self::assertStringContainsString('Verwaiste Seite', $technical->filter('tbody')->text());
        self::assertCount(0, $technical->filter('details'));
        self::assertCount(0, $technical->filter('a[href^="#aufgabe-"]'));

        $competitor = $this->client->request('GET', '/opportunities?gruppe=competitor');
        self::assertCount(1, $competitor->filter('tbody tr'));
    }

    public function testUrlWithAllThreeKindsShowsUpInEveryTabWithOnlyItsOwnTypes(): void
    {
        $this->opportunity('https://a.test/k/alles', 'ctr_leak');
        $this->opportunity('https://a.test/k/alles', 'broken_link', keyword: 'https://kaputt.test');
        $this->opportunity('https://a.test/k/alles', 'competitor_keyword_gap');

        $improve = $this->client->request('GET', '/opportunities?gruppe=improve');
        self::assertStringContainsString('CTR-Schwäche', $improve->filter('tbody')->text());
        self::assertStringNotContainsString('Kaputter externer Link', $improve->filter('tbody')->text());

        $technical = $this->client->request('GET', '/opportunities?gruppe=technical');
        self::assertStringContainsString('Kaputter externer Link', $technical->filter('tbody')->text());
        self::assertStringNotContainsString('CTR-Schwäche', $technical->filter('tbody')->text());

        $competitor = $this->client->request('GET', '/opportunities?gruppe=competitor');
        self::assertStringContainsString('Konkurrenz-Lücke', $competitor->filter('tbody')->text());
    }

    public function testUnknownTabAndForeignTypeFallBack(): void
    {
        $this->opportunity('https://a.test/k/a', 'ctr_leak');

        $crawler = $this->client->request('GET', '/opportunities?gruppe=quatsch&type=broken_link');

        self::assertResponseIsSuccessful();
        self::assertCount(1, $crawler->filter('tbody tr'));
    }
}
