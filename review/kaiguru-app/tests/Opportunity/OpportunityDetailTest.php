<?php

declare(strict_types=1);

namespace App\Tests\Opportunity;

use App\Security\KaiguruUser;
use App\Task\CmsType;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Detailseite und „Aufgabe anlegen“ gegen das echte Schema, jeder Test rollt seine Daten zurück.
 */
final class OpportunityDetailTest extends WebTestCase
{
    private const URL = 'https://a.test/k/stahl';

    private KernelBrowser $client;
    private Connection $db;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['main_user']));
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function opportunity(string $type = 'ctr_leak', string $url = self::URL, ?string $cmsId = null, string $priority = 'low'): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_seo_opportunities (tenant, locale, opportunity_type, url, keyword, status, priority, cms_id)
             VALUES ('demo', 'de-DE', ?, ?, ?, 'new', ?, ?) RETURNING id",
            [$type, $url, 'kw-'.$type, $priority, $cmsId],
        );
    }

    /**
     * @param array<string, string> $overrides
     */
    private function submit(int $id, array $overrides = [], string $tab = 'improve'): void
    {
        $form = $this->client->request('GET', '/opportunities/'.$id.'?gruppe='.$tab)->selectButton('Aufgabe anlegen')->form();
        $this->client->submit($form, $overrides + ['title' => 'Stahl']);
    }

    public function testDetailShowsTheWholeGroupAndTheGuessedType(): void
    {
        $id = $this->opportunity('ctr_leak');
        $this->opportunity('striking_distance', priority: 'high');

        $crawler = $this->client->request('GET', '/opportunities/'.$id);

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('kw-ctr_leak', $crawler->filter('section')->text());
        self::assertStringContainsString('kw-striking_distance', $crawler->filter('section')->text());
        self::assertSame('shopware_category', $crawler->filter('select[name=cms_type] option[selected]')->attr('value'));
        self::assertSame('high', $crawler->filter('select[name=priority] option[selected]')->attr('value'));
    }

    public function testKeywordsAverageAcrossAllRows(): void
    {
        $id = $this->opportunity();
        $insert = "INSERT INTO demo.gsc_page_queries (sales_channel, url, date, query, impressions, clicks, avg_position) VALUES ('de', ?, current_date, 'stahl', ?, 1, ?)";
        $this->db->executeStatement($insert, [self::URL, 10, 4]);
        $this->db->executeStatement($insert, [self::URL, 10, 8]);
        $this->db->executeStatement("INSERT INTO demo.gsc_page_queries (sales_channel, url, date, query, impressions, clicks, avg_position) VALUES ('at', ?, current_date, 'fremdmarkt', 10, 1, 1)", [self::URL]);

        $row = $this->client->request('GET', '/opportunities/'.$id)->filter('#gsc-keywords tbody tr');

        self::assertCount(1, $row);
        self::assertStringContainsString('stahl 6.0 20 2 10,0 %', $row->text());
    }

    public function testOptimizationHistoryShowsPositionBeforeAndNow(): void
    {
        $id = $this->opportunity();
        $taskId = (int) $this->db->fetchOne("INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, url, status) VALUES ('demo', 't', 'shopware_category', 'de-AT', ?, 'review') RETURNING id", ['https://andere.test/']);
        $this->db->executeStatement("INSERT INTO demo_cf.content_optimizations (task_id, url, locale, cms_type, version, tenant, position_before, fields_changed) VALUES (?, ?, 'de-AT', 'shopware_category', 1, 'demo', 9.5, '{name,description}')", [$taskId, self::URL]);
        $this->db->executeStatement("INSERT INTO demo.gsc_page_queries (sales_channel, url, date, query, impressions, clicks, avg_position) VALUES ('at', ?, current_date, 'stahl', 10, 1, 3)", [self::URL]);

        $text = $this->client->request('GET', '/opportunities/'.$id)->filter('#optimizations tbody')->text();

        self::assertStringContainsString('name, description 9.5', $text);
        self::assertStringContainsString('3.0 ▲', $text);
    }

    public function testAcceptCreatesTheTaskAndAcceptsTheGroup(): void
    {
        $first = $this->opportunity('ctr_leak', cmsId: 'cat-1');
        $second = $this->opportunity('blog_decline');
        $other = $this->opportunity('ctr_leak', 'https://a.test/k/anders');
        $this->db->executeStatement("INSERT INTO demo_cf.cf_category_data (tenant, category_id, sales_channel, missing_data_hints) VALUES ('demo', 'cat-1', 'de', 'Pflegehinweis fehlt')");

        $this->submit($first, ['create_social_posts' => '1']);

        $task = $this->db->fetchAssociative('SELECT * FROM demo_cf.cf_tasks WHERE id = (SELECT task_id FROM demo_cf.cf_seo_opportunities WHERE id = ?)', [$first]);
        self::assertIsArray($task);
        self::assertResponseRedirects('/tasks/'.$task['id'].'?tenant=demo');
        self::assertSame('open', $task['status']);
        self::assertSame('Stahl', $task['title']);
        self::assertSame('cat-1', $task['cms_id']);
        self::assertSame('shopware_category', $task['cms_type']);
        self::assertSame(self::URL, $task['url']);
        self::assertSame('test@example.test', $task['created_by']);
        self::assertTrue($task['create_social_posts']);
        self::assertFalse($task['analyze_competitors']);
        self::assertSame('Fehlende Daten laut Kategoriepflege: Pflegehinweis fehlt', $task['custom_prompt']);

        $status = fn (int $id): mixed => $this->db->fetchOne('SELECT status FROM demo_cf.cf_seo_opportunities WHERE id = ?', [$id]);
        self::assertSame(['accepted', 'accepted', 'new'], [$status($first), $status($second), $status($other)]);

        $this->client->followRedirect();
        self::assertSelectorTextContains('main p', 'Aufgabe '.$task['id'].' angelegt.');
    }

    public function testSecondSubmitDoesNotCreateAnotherTask(): void
    {
        $id = $this->opportunity();
        $form = $this->client->request('GET', '/opportunities/'.$id)->selectButton('Aufgabe anlegen')->form();
        $this->client->submit($form, ['title' => 'Stahl']);
        $this->client->submit($form, ['title' => 'Stahl']);

        self::assertResponseRedirects('/opportunities?tenant=demo&status=all');
        self::assertSame(1, (int) $this->db->fetchOne('SELECT count(*) FROM demo_cf.cf_tasks WHERE opportunity_id = ?', [$id]));
    }

    public function testAcceptRejectsBadInputWithoutWriting(): void
    {
        $id = $this->opportunity();
        $token = $this->client->request('GET', '/opportunities/'.$id)->filter('form[action*=accept] input[name=_token]')->attr('value');
        $valid = ['gruppe' => 'improve', '_token' => $token, 'title' => 'Stahl', 'cms_type' => 'shopware_product', 'locale' => 'de-DE', 'priority' => 'low', 'url' => self::URL];

        foreach ([['title' => '  '], ['cms_type' => 'x'], ['locale' => 'fr-FR'], ['priority' => 'x'], ['url' => 'javascript:alert(1)'], ['url' => 'ftp://a.test/']] as $bad) {
            $this->client->request('POST', '/opportunities/'.$id.'/accept', $bad + $valid);
            self::assertResponseRedirects('/opportunities/'.$id.'?tenant=demo&gruppe=improve');
        }

        $this->client->request('POST', '/opportunities/'.$id.'/accept', ['_token' => 'falsch'] + $valid);
        self::assertResponseStatusCodeSame(403);
        self::assertSame(0, (int) $this->db->fetchOne('SELECT count(*) FROM demo_cf.cf_tasks WHERE opportunity_id = ?', [$id]));
    }

    public function testCompetitorGapNeedsAnOwnUrl(): void
    {
        $id = $this->opportunity('competitor_keyword_gap', 'https://konkurrenz.test/x');

        $this->submit($id, ['url' => ''], 'competitor');
        self::assertResponseRedirects('/opportunities/'.$id.'?tenant=demo&gruppe=competitor');

        $this->submit($id, ['url' => 'https://a.test/eigene-seite'], 'competitor');
        self::assertResponseStatusCodeSame(303);
        self::assertSame('https://a.test/eigene-seite', $this->db->fetchOne('SELECT url FROM demo_cf.cf_tasks WHERE opportunity_id = ?', [$id]));
    }

    public function testRunningTaskAndCooldownHideTheForm(): void
    {
        $id = $this->opportunity();
        $this->db->executeStatement("INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, url, status, updated_at) VALUES ('demo', 't', 'shopware_category', 'de-DE', ?, 'creating', now())", [self::URL]);
        $crawler = $this->client->request('GET', '/opportunities/'.$id);
        self::assertCount(0, $crawler->filter('form'));
        self::assertStringContainsString('(creating)', $crawler->filter('main')->text());

        $cooling = $this->opportunity(url: 'https://a.test/k/fertig');
        $this->db->executeStatement("INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, url, status, updated_at) VALUES ('demo', 't', 'shopware_category', 'de-DE', 'https://a.test/k/fertig', 'published', now())");
        $crawler = $this->client->request('GET', '/opportunities/'.$cooling);
        self::assertCount(0, $crawler->filter('form'));
        self::assertStringContainsString('Beobachtung bis', $crawler->filter('main')->text());
    }

    public function testUnknownOrClosedOpportunityGoesBackToTheList(): void
    {
        $this->client->request('GET', '/opportunities/999999');
        self::assertResponseRedirects('/opportunities?tenant=demo&status=all');
    }

    public function testForeignSchemeIsNotRenderedAsLink(): void
    {
        $id = $this->opportunity(url: 'javascript:alert(1)');

        $crawler = $this->client->request('GET', '/opportunities/'.$id);

        self::assertCount(0, $crawler->filter('a[href^="javascript"]'));
    }

    public function testCmsTypeGuess(): void
    {
        self::assertSame('shopware_blog', CmsType::guess('https://a.test/stahlmagazin/x'));
        self::assertSame('shopware_glossary', CmsType::guess('https://a.test/k/glossar/stahl'));
        self::assertSame('shopware_category', CmsType::guess('https://a.test/k/stahl'));
        self::assertSame('shopware_product', CmsType::guess('https://a.test/produkt'));
        self::assertSame('shopware_product', CmsType::guess(null));
    }

    public function testAcceptOnlyTakesTheFindingsOfItsOwnTab(): void
    {
        $content = $this->opportunity('ctr_leak');
        $technical = $this->opportunity('broken_link');
        $gap = $this->opportunity('competitor_keyword_gap');

        $this->submit($content);

        $status = fn (int $id): mixed => $this->db->fetchOne('SELECT status FROM demo_cf.cf_seo_opportunities WHERE id = ?', [$id]);
        self::assertSame(['accepted', 'new', 'new'], [$status($content), $status($technical), $status($gap)]);
        self::assertSame($content, (int) $this->db->fetchOne('SELECT opportunity_id FROM demo_cf.cf_tasks ORDER BY id DESC LIMIT 1'));
    }

    public function testTechnicalFindingsOfferNoTaskAndCannotBeAccepted(): void
    {
        $id = $this->opportunity('broken_link', 'https://a.test/k/a');

        $crawler = $this->client->request('GET', '/opportunities/'.$id.'?gruppe=technical');
        self::assertResponseIsSuccessful();
        self::assertCount(0, $crawler->filter('form[action*=accept]'));
        self::assertStringContainsString('Hier entsteht keine Textaufgabe', $crawler->filter('main')->text());

        $this->client->request('POST', '/opportunities/'.$id.'/accept', ['gruppe' => 'technical', '_token' => 'egal', 'title' => 'x']);
        self::assertResponseStatusCodeSame(403);
        self::assertSame(0, (int) $this->db->fetchOne('SELECT count(*) FROM demo_cf.cf_tasks WHERE opportunity_id = ?', [$id]));
    }
}
