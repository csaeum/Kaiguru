<?php

declare(strict_types=1);

namespace App\Tests\Task;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Nur-Lesen sieht Aufgaben, Entwürfe und den Papierkorb, aber keinen einzigen Schreibknopf (Issue #507).
 * Der Server verweigert das Schreiben ohnehin, die Oberfläche soll nichts anbieten, was dann 403 ergibt.
 */
final class ViewerInterfaceTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;
    private int $task;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->task = (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_tasks (tenant, title, url, cms_type, cms_id, locale, status, task_type, updated_at)
             VALUES ('demo', 'sichtbar', 'https://shop.test/a', 'shopware_product', 'abc', 'de-DE', 'review', 'product', now()) RETURNING id",
        );
        $this->db->executeStatement(
            "INSERT INTO demo_cf.content_drafts (task_id, status, platform, meta_title, body, extra) VALUES (?, 'draft', NULL, 'Titel', 'Text', '{}'::jsonb)",
            [$this->task],
        );
        $this->db->executeStatement("INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, status, task_type, deleted_at, updated_at) VALUES ('demo', 'im-papierkorb', 'shopware_product', 'de-DE', 'open', 'product', now(), now())");
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function login(string $level): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], [$level]));
    }

    public function testMainUserSeesTheWorkflowButtonsAsAReference(): void
    {
        $this->login('main_user');
        $this->client->request('GET', '/tasks/'.$this->task);

        self::assertResponseIsSuccessful();
        self::assertSelectorExists('#workflow');
        self::assertGreaterThan(0, $this->client->getCrawler()->filter('main form[method=post]')->count());
    }

    public function testViewerSeesTheTaskButNoWriteForm(): void
    {
        $this->login('viewer');
        $crawler = $this->client->request('GET', '/tasks/'.$this->task);

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('main', 'sichtbar');
        self::assertSelectorNotExists('#workflow');
        self::assertCount(0, $crawler->filter('main form[method=post]'), 'Nur-Lesen darf kein Formular zum Schreiben sehen.');
    }

    public function testViewerSeesTheTrashWithoutRestoreOrDelete(): void
    {
        $this->login('viewer');
        $crawler = $this->client->request('GET', '/trash');

        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('main', 'im-papierkorb');
        self::assertCount(0, $crawler->filter('main form[method=post]'));
    }

    public function testMainUserMayRestoreButNotDeleteForGood(): void
    {
        $this->login('main_user');
        $crawler = $this->client->request('GET', '/trash');

        self::assertGreaterThan(0, $crawler->filter('form[action*="/restore"]')->count());
        self::assertCount(0, $crawler->filter('form[action*="/delete"]'));
    }

    public function testProjectAdminMayDeleteForGood(): void
    {
        $this->login('project_admin');
        $crawler = $this->client->request('GET', '/trash');

        self::assertGreaterThan(0, $crawler->filter('form[action*="/delete"]')->count());
    }

    public function testViewerCanNotOpenTheFormPages(): void
    {
        $this->login('viewer');

        $this->client->request('GET', '/tasks/new');
        self::assertResponseStatusCodeSame(403);
        $draft = (int) $this->db->fetchOne('SELECT id FROM demo_cf.content_drafts WHERE task_id = ?', [$this->task]);
        $this->client->request('GET', \sprintf('/tasks/%d/drafts/%d/edit', $this->task, $draft));
        self::assertResponseStatusCodeSame(403);
    }

    public function testViewerSeesNoNewTaskLinkInTheMenu(): void
    {
        $this->login('viewer');
        $this->client->request('GET', '/uebersicht');

        self::assertResponseIsSuccessful();
        self::assertSelectorNotExists('nav a[href*="/tasks/new"]');
        self::assertSelectorExists('nav a[href*="/board"]');
    }
}
