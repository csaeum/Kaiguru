<?php

declare(strict_types=1);

namespace App\Tests\Task;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Board, Veröffentlicht und neue Aufgabe gegen das echte Schema, jeder Test rollt seine Daten zurück.
 */
final class TaskPagesTest extends WebTestCase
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
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['main_user']));
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function task(string $status = 'open', string $locale = 'de-DE', ?string $url = null, string $title = 'Aufgabe', string $cmsType = 'shopware_product', string $priority = 'medium'): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, url, status, priority, updated_at)
             VALUES ('demo', ?, ?, ?, ?, ?, ?, now()) RETURNING id",
            [$title, $cmsType, $locale, $url, $status, $priority],
        );
    }

    public function testBoardFoldsStatusesIntoColumnsAndHidesPublished(): void
    {
        $this->task('open', title: 'offen');
        $this->task('qa', title: 'in-qa');
        $this->task('qa_failed', title: 'qa-kaputt');
        $this->task('publish_failed', title: 'publish-kaputt');
        $this->task('published', title: 'schon-live');

        $crawler = $this->client->request('GET', '/board');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('offen', $crawler->filter('[data-column=open]')->text());
        $review = $crawler->filter('[data-column=review]')->text();
        self::assertStringContainsString('in-qa', $review);
        self::assertStringContainsString('qa-kaputt', $review);
        self::assertStringContainsString('QA fehlgeschlagen', $review);
        self::assertStringContainsString('publish-kaputt', $crawler->filter('[data-column=approved]')->text());
        self::assertStringNotContainsString('schon-live', $crawler->filter('main')->text());
    }

    public function testBoardLeavesOutTrashAndShowsSiblings(): void
    {
        $url = 'https://a.test/x';
        $first = $this->task(url: $url);
        $second = $this->task(locale: 'de-AT', url: $url);
        $this->db->executeStatement("UPDATE demo_cf.cf_tasks SET deleted_at = now(), title = 'im-papierkorb' WHERE id = ?", [$this->task()]);

        $crawler = $this->client->request('GET', '/board');

        self::assertStringNotContainsString('im-papierkorb', $crawler->filter('main')->text());
        self::assertCount(1, $crawler->filter('article a[href^="/tasks/'.$second.'?"]:not(.block)'));
        self::assertCount(1, $crawler->filter('article a[href^="/tasks/'.$first.'?"]:not(.block)'));
    }

    public function testBoardFilters(): void
    {
        $this->task(locale: 'de-AT', title: 'at-task');
        $this->task(cmsType: 'shopware_blog', title: 'blog-task');
        $this->task(priority: 'high', title: 'wichtig-task');

        self::assertCount(1, $this->client->request('GET', '/board?locale=de-AT')->filter('article'));
        self::assertCount(1, $this->client->request('GET', '/board?cms_type=shopware_blog')->filter('article'));
        self::assertCount(1, $this->client->request('GET', '/board?priority=high')->filter('article'));
    }

    public function testPublishedListsOnlyPublishedAndNoForeignLinks(): void
    {
        $this->task('published', url: 'https://a.test/live', title: 'live-task');
        $this->task('published', url: 'javascript:alert(1)', title: 'komisch-task');
        $this->task('review', title: 'nicht-live');

        $crawler = $this->client->request('GET', '/published');

        self::assertResponseIsSuccessful();
        self::assertCount(2, $crawler->filter('tbody tr'));
        self::assertCount(1, $crawler->filter('a[href="https://a.test/live"]'));
        self::assertCount(0, $crawler->filter('a[href^="javascript"]'));
        self::assertCount(0, $this->client->request('GET', '/published?locale=de-CH')->filter('tbody tr'));
    }

    public function testNewTaskIsStoredAndDoesNotStartAnything(): void
    {
        $form = $this->client->request('GET', '/tasks/new')->selectButton('Aufgabe anlegen')->form();
        $this->client->submit($form, [
            'title' => ' Neue Seite ',
            'cms_type' => 'shopware_blog',
            'locale' => 'de-CH',
            'url' => 'https://a.test/neu',
            'priority' => 'high',
            'task_type' => 'blog',
            'notes' => 'nur intern',
            'custom_prompt' => 'locker schreiben',
        ]);

        $task = $this->db->fetchAssociative("SELECT * FROM demo_cf.cf_tasks WHERE title = 'Neue Seite'");
        self::assertIsArray($task);
        self::assertResponseRedirects('/tasks/'.$task['id'].'?tenant=demo');
        self::assertSame('open', $task['status']);
        self::assertSame('blog', $task['task_type']);
        self::assertSame('de-CH', $task['locale']);
        self::assertSame('nur intern', $task['notes']);
        self::assertSame('locker schreiben', $task['custom_prompt']);
        self::assertTrue($task['auto_advance']);
        self::assertFalse($task['create_social_posts']);
        self::assertSame('test@example.test', $task['created_by']);
        self::assertNull($task['opportunity_id']);

        $crawler = $this->client->followRedirect();
        self::assertSelectorTextContains('main p', 'Aufgabe '.$task['id'].' angelegt.');
        self::assertStringContainsString('nur intern', $crawler->filter('main')->text());
    }

    public function testUncheckedAutoAdvanceIsStored(): void
    {
        $form = $this->client->request('GET', '/tasks/new')->selectButton('Aufgabe anlegen')->form();
        $autoAdvance = $form['auto_advance'];
        \assert($autoAdvance instanceof \Symfony\Component\DomCrawler\Field\ChoiceFormField);
        $autoAdvance->untick();
        $this->client->submit($form, ['title' => 'Manuell']);

        self::assertFalse($this->db->fetchOne("SELECT auto_advance FROM demo_cf.cf_tasks WHERE title = 'Manuell'"));
    }

    public function testNewTaskRejectsBadInput(): void
    {
        $token = $this->client->request('GET', '/tasks/new')->filter('input[name=_token]')->attr('value');
        $valid = ['_token' => $token, 'title' => 'Fehler', 'cms_type' => 'shopware_product', 'locale' => 'de-DE', 'priority' => 'low', 'task_type' => 'product'];

        foreach ([['title' => ' '], ['task_type' => 'x'], ['cms_type' => 'x'], ['url' => 'javascript:alert(1)']] as $bad) {
            $this->client->request('POST', '/tasks/new', $bad + $valid);
            self::assertResponseRedirects('/tasks/new?tenant=demo');
        }
        $this->client->request('POST', '/tasks/new', ['_token' => 'falsch'] + $valid);
        self::assertResponseStatusCodeSame(403);
        self::assertSame(0, (int) $this->db->fetchOne("SELECT count(*) FROM demo_cf.cf_tasks WHERE title = 'Fehler'"));
    }

    public function testTaskPageShowsOpportunitiesAndMissingTaskIsNotFound(): void
    {
        $id = $this->task(title: 'mit-opp');
        $this->db->executeStatement("INSERT INTO demo_cf.cf_seo_opportunities (tenant, locale, opportunity_type, url, keyword, status, task_id) VALUES ('demo', 'de-DE', 'ctr_leak', 'https://a.test/o', 'stahl', 'accepted', ?)", [$id]);

        $crawler = $this->client->request('GET', '/tasks/'.$id);
        self::assertResponseIsSuccessful();
        self::assertStringContainsString('stahl', $crawler->filter('#opportunities')->text());

        $this->client->request('GET', '/tasks/999999');
        self::assertResponseStatusCodeSame(404);
    }
}
