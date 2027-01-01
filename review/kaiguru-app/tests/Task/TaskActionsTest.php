<?php

declare(strict_types=1);

namespace App\Tests\Task;

use App\Security\KaiguruUser;
use App\Task\N8nTrigger;
use App\Task\TaskLifecycle;
use App\Task\TaskStatus;
use App\Tests\Support\GivesAgentPrerequisites;
use App\Tests\Support\RecordedRequests;
use Doctrine\DBAL\Connection;
use PHPUnit\Framework\Attributes\DataProvider;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;
use Symfony\Component\HttpClient\MockHttpClient;

/**
 * Statuswechsel und Papierkorb gegen das echte Schema. n8n ist im Test durch eine Attrappe ersetzt.
 */
final class TaskActionsTest extends WebTestCase
{
    use GivesAgentPrerequisites;

    private KernelBrowser $client;
    private Connection $db;
    private RecordedRequests $http;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        // PHPStan reads the dev container, this service only exists in the test environment.
        // @phpstan-ignore symfonyContainer.serviceNotFound
        $http = static::getContainer()->get(RecordedRequests::class);
        \assert($http instanceof RecordedRequests);
        $this->http = $http;
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['main_user']));
        $this->givePrerequisites($this->db);
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function task(string $status = 'open'): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, status, task_type, updated_at)
             VALUES ('demo', 't', 'shopware_product', 'de-DE', ?, 'product', now()) RETURNING id",
            [$status],
        );
    }

    private function draft(int $taskId, string $status = 'draft', ?string $platform = null): int
    {
        return (int) $this->db->fetchOne(
            'INSERT INTO demo_cf.content_drafts (task_id, status, platform) VALUES (?, ?, ?) RETURNING id',
            [$taskId, $status, $platform],
        );
    }

    private function tokenFromTask(): string
    {
        $id = $this->task();

        return (string) $this->client->request('GET', '/tasks/'.$id)->filter('#workflow input[name=_token]')->attr('value');
    }

    private function statusOf(int $id): string
    {
        return (string) $this->db->fetchOne('SELECT status FROM demo_cf.cf_tasks WHERE id = ?', [$id]);
    }

    public function testTriggerStatusChangesAndNotifiesN8n(): void
    {
        $id = $this->task();
        $form = $this->client->request('GET', '/tasks/'.$id)->selectButton('Weiter: Briefing')->form();

        $this->client->submit($form);

        self::assertResponseRedirects('/tasks/'.$id.'?tenant=demo');
        self::assertSame('briefing', $this->statusOf($id));
        self::assertCount(1, $this->http->requests);
        $request = $this->http->requests[0];
        self::assertSame('POST', $request['method']);
        self::assertSame('https://n8n.test/webhook', $request['url']);
        self::assertSame(
            ['tenant' => 'demo', 'task_id' => $id, 'status' => 'briefing', 'task_type' => 'product'],
            json_decode((string) $request['options']['body'], true, 3, \JSON_THROW_ON_ERROR),
        );
        self::assertContains('X-Internal-Token: test-token', $request['options']['normalized_headers']['x-internal-token']);
    }

    public function testMissingPrerequisitesStartNothing(): void
    {
        $id = $this->task();
        $token = $this->tokenFromTask();
        $this->db->executeStatement('DELETE FROM demo.site_crawl_runs');
        $this->db->executeStatement("DELETE FROM shared.tenant_credentials WHERE tenant_slug = 'demo' AND service = 'shopware_write'");

        $page = $this->client->request('GET', '/tasks/'.$id);
        self::assertStringContainsString('Sitecrawl', $page->filter('#prerequisites')->text());
        self::assertStringContainsString('Schreibzugang', $page->filter('#prerequisites')->text());
        self::assertNotNull($page->selectButton('Weiter: Briefing')->attr('disabled'));

        $this->client->request('POST', '/tasks/'.$id.'/status', ['_token' => $token, 'new_status' => 'briefing']);

        self::assertSame('open', $this->statusOf($id));
        self::assertSame([], $this->http->requests);
        self::assertStringContainsString('Es wurde nichts gestartet.', $this->client->followRedirect()->text());
    }

    public function testNonTriggerStatusDoesNotNotifyN8n(): void
    {
        $id = $this->task('qa');
        $form = $this->client->request('GET', '/tasks/'.$id)->selectButton('Weiter: Review')->form();

        $this->client->submit($form);

        self::assertSame('review', $this->statusOf($id));
        self::assertSame([], $this->http->requests);
    }

    public function testRetriggerSendsTheCurrentStatusAgain(): void
    {
        $id = $this->task('creating');
        $form = $this->client->request('GET', '/tasks/'.$id)->selectButton('Erstellen erneut auslösen')->form();
        $this->client->submit($form);

        self::assertSame('creating', $this->statusOf($id));
        self::assertCount(1, $this->http->requests);
    }

    public function testApprovedAlsoApprovesTheNewestMainDraftOnly(): void
    {
        $id = $this->task('review');
        $old = $this->draft($id);
        $main = $this->draft($id);
        $social = $this->draft($id, 'draft', 'facebook');

        static::getContainer()->get(TaskLifecycle::class)->changeStatus('demo', $id, 'approved', true);

        self::assertSame('approved', $this->statusOf($id));
        $status = fn (int $draft): mixed => $this->db->fetchOne('SELECT status FROM demo_cf.content_drafts WHERE id = ?', [$draft]);
        self::assertSame(['draft', 'approved', 'draft'], [$status($old), $status($main), $status($social)]);
    }

    /**
     * @return iterable<string, array{string, string}>
     */
    public static function forbiddenTransitions(): iterable
    {
        yield 'QA ohne Review direkt freigeben' => ['qa', 'approved'];
        yield 'Review über den Statusknopf freigeben' => ['review', 'approved'];
        yield 'offen direkt veröffentlichen' => ['open', 'published'];
        yield 'freigegeben ohne Agent 5 veröffentlichen' => ['approved', 'published'];
        yield 'Schritte überspringen' => ['open', 'creating'];
    }

    #[DataProvider('forbiddenTransitions')]
    public function testForbiddenTransitionIsRefusedAndStartsNothing(string $from, string $to): void
    {
        $id = $this->task($from);
        $token = $this->tokenFromTask();

        $this->client->request('POST', '/tasks/'.$id.'/status', ['_token' => $token, 'new_status' => $to]);

        self::assertSame($from, $this->statusOf($id));
        self::assertSame([], $this->http->requests);
        self::assertResponseRedirects();
        self::assertStringContainsString('nicht vorgesehen', $this->client->followRedirect()->filter('main')->text());
    }

    public function testReviewOffersNoWayForwardAndUnskippedStepWarns(): void
    {
        $review = $this->client->request('GET', '/tasks/'.$this->task('review'));
        self::assertStringNotContainsString('Weiter:', $review->filter('#workflow')->text());

        $qa = $this->task('qa');
        self::assertStringContainsString('übersprungen', (string) $this->client->request('GET', '/tasks/'.$qa)->selectButton('Weiter: Review')->closest('form')?->attr('onsubmit'));

        $this->db->executeStatement("INSERT INTO demo_cf.cf_agent_runs (task_id, agent, status) VALUES (?, 'agent4', 'success')", [$qa]);
        self::assertNull($this->client->request('GET', '/tasks/'.$qa)->selectButton('Weiter: Review')->closest('form')?->attr('onsubmit'));
    }

    public function testBadStatusAndBadTokenChangeNothing(): void
    {
        $id = $this->task();
        $token = $this->tokenFromTask();

        $this->client->request('POST', '/tasks/'.$id.'/status', ['_token' => $token, 'new_status' => 'unsinn']);
        self::assertResponseStatusCodeSame(400);

        $this->client->request('POST', '/tasks/'.$id.'/status', ['_token' => 'falsch', 'new_status' => 'briefing']);
        self::assertResponseStatusCodeSame(403);

        self::assertSame('open', $this->statusOf($id));
        self::assertSame([], $this->http->requests);
    }

    public function testTrashedTaskIsNotChangedAndStartsNothing(): void
    {
        $id = $this->task();
        $token = $this->tokenFromTask();
        $this->db->executeStatement('UPDATE demo_cf.cf_tasks SET deleted_at = now() WHERE id = ?', [$id]);

        $this->client->request('POST', '/tasks/'.$id.'/status', ['_token' => $token, 'new_status' => 'briefing']);

        self::assertSame('open', $this->statusOf($id));
        self::assertSame([], $this->http->requests);
        $crawler = $this->client->followRedirect();
        self::assertStringContainsString('Papierkorb', $crawler->filter('main')->text());
        self::assertCount(0, $crawler->filter('#workflow'));
    }

    public function testResetClearsWorkButKeepsTheTask(): void
    {
        $id = $this->task('review');
        $draft = $this->draft($id);
        $this->db->executeStatement("UPDATE demo_cf.cf_tasks SET briefing_data = '{\"a\":1}' WHERE id = ?", [$id]);
        $form = $this->client->request('GET', '/tasks/'.$id)->selectButton('Zurück auf offen')->form();

        $this->client->submit($form);

        $task = $this->db->fetchAssociative('SELECT status, briefing_data, deleted_at FROM demo_cf.cf_tasks WHERE id = ?', [$id]);
        self::assertSame(['status' => 'open', 'briefing_data' => null, 'deleted_at' => null], $task);
        self::assertNotNull($this->db->fetchOne('SELECT deleted_at FROM demo_cf.content_drafts WHERE id = ?', [$draft]));
        self::assertSame([], $this->http->requests);
    }

    public function testAutoAdvanceToggles(): void
    {
        $id = $this->task();
        $this->client->submit($this->client->request('GET', '/tasks/'.$id)->selectButton('Automatik an')->form());
        self::assertFalse($this->db->fetchOne('SELECT auto_advance FROM demo_cf.cf_tasks WHERE id = ?', [$id]));

        $this->client->submit($this->client->request('GET', '/tasks/'.$id)->selectButton('Automatik aus')->form());
        self::assertTrue($this->db->fetchOne('SELECT auto_advance FROM demo_cf.cf_tasks WHERE id = ?', [$id]));
    }

    public function testDeleteRestoreKeepOpportunitiesConsistent(): void
    {
        $id = $this->task('review');
        $opportunity = (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_seo_opportunities (tenant, locale, opportunity_type, url, keyword, status, task_id)
             VALUES ('demo', 'de-DE', 'ctr_leak', 'https://a.test/d', 'k', 'accepted', ?) RETURNING id",
            [$id],
        );

        // The trash may already hold other deleted tasks, so compare against the count before.
        $before = $this->client->request('GET', '/trash')->filter('tbody tr')->count();

        $this->client->submit($this->client->request('GET', '/tasks/'.$id)->selectButton('Löschen')->form());
        self::assertResponseRedirects('/board?tenant=demo');
        self::assertSame(['status' => 'new', 'task_id' => null], $this->db->fetchAssociative('SELECT status, task_id FROM demo_cf.cf_seo_opportunities WHERE id = ?', [$opportunity]));

        $trash = $this->client->request('GET', '/trash');
        self::assertCount($before + 1, $trash->filter('tbody tr'));
        self::assertCount(0, $trash->selectButton('Löschen')->filter('tbody button'));

        $this->client->submit($trash->selectButton('Wiederherstellen')->form());
        self::assertNull($this->db->fetchOne('SELECT deleted_at FROM demo_cf.cf_tasks WHERE id = ?', [$id]));
    }

    public function testPublishedTaskKeepsItsOpportunityWhenDeleted(): void
    {
        $id = $this->task('published');
        $opportunity = (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_seo_opportunities (tenant, locale, opportunity_type, url, keyword, status, task_id)
             VALUES ('demo', 'de-DE', 'ctr_leak', 'https://a.test/p', 'k', 'accepted', ?) RETURNING id",
            [$id],
        );

        $this->client->submit($this->client->request('GET', '/tasks/'.$id)->selectButton('Löschen')->form());

        self::assertSame('accepted', $this->db->fetchOne('SELECT status FROM demo_cf.cf_seo_opportunities WHERE id = ?', [$opportunity]));
    }

    public function testPurgeIsAdminOnlyAndOnlyFromTrash(): void
    {
        $id = $this->task();
        $token = $this->tokenFromTask();
        $this->db->executeStatement("INSERT INTO demo_cf.agent_errors (task_id, agent, error_message) VALUES (?, 'agent1', 'x')", [$id]);

        $this->client->request('POST', '/trash/'.$id.'/delete', ['_token' => $token]);
        self::assertResponseStatusCodeSame(403);

        $this->client->loginUser(new KaiguruUser('2', 'Admin', 'admin@example.test', null, ['demo'], ['admin']));
        $token = $this->tokenFromTask();
        $this->client->request('POST', '/trash/'.$id.'/delete', ['_token' => $token]);
        self::assertNotFalse($this->db->fetchOne('SELECT 1 FROM demo_cf.cf_tasks WHERE id = ?', [$id]));

        $this->db->executeStatement('UPDATE demo_cf.cf_tasks SET deleted_at = now() WHERE id = ?', [$id]);
        $this->client->request('POST', '/trash/'.$id.'/delete', ['_token' => $token]);
        self::assertFalse($this->db->fetchOne('SELECT 1 FROM demo_cf.cf_tasks WHERE id = ?', [$id]));
        self::assertFalse($this->db->fetchOne('SELECT 1 FROM demo_cf.agent_errors WHERE task_id = ?', [$id]));
    }

    public function testRunsAndErrorsAreShown(): void
    {
        $id = $this->task('creating');
        $this->db->executeStatement("INSERT INTO demo_cf.agent_errors (task_id, agent, error_message) VALUES (?, 'agent3', 'Dify antwortet nicht')", [$id]);
        $insert = 'INSERT INTO demo_cf.cf_agent_runs (task_id, agent, status, started_at, error_message) VALUES (?, ?, ?, now() - make_interval(mins => ?), ?)';
        $this->db->executeStatement($insert, [$id, 'agent1', 'success', 90, null]);
        $this->db->executeStatement($insert, [$id, 'agent2', 'error', 60, 'Recherche kaputt']);
        $this->db->executeStatement($insert, [$id, 'agent3', 'running', 30, null]);
        $this->db->executeStatement($insert, [$id, 'agent3', 'error', 120, 'alter Fehler']);

        $crawler = $this->client->request('GET', '/tasks/'.$id);

        self::assertStringContainsString('Dify antwortet nicht', $crawler->filter('#agent-errors')->text());
        $runs = $crawler->filter('#agent-runs')->text();
        self::assertStringContainsString('Briefing: erfolgreich', $runs);
        self::assertStringContainsString('Recherche kaputt', $runs);
        self::assertStringContainsString('möglicherweise hängengeblieben', $runs);
        self::assertStringNotContainsString('alter Fehler', $runs);
    }

    public function testFailedWebhookIsLoggedForTheTask(): void
    {
        $id = $this->task();
        $this->http->status = 500;
        $form = $this->client->request('GET', '/tasks/'.$id)->selectButton('Weiter: Briefing')->form();

        $this->client->submit($form);

        self::assertSame('briefing', $this->statusOf($id));
        self::assertSame('HTTP 500: kaputt', $this->db->fetchOne("SELECT error_message FROM demo_cf.agent_errors WHERE task_id = ? AND agent = 'n8n-webhook'", [$id]));
    }

    public function testWithoutWebhookNothingIsSent(): void
    {
        $sent = 0;
        $client = new MockHttpClient(static function () use (&$sent): never {
            ++$sent;
            throw new \LogicException('Must not be called.');
        });
        $trigger = new N8nTrigger($client, $this->db, '', '');

        $trigger->queue('demo', 1, 'briefing', 'product');
        $trigger->send();

        self::assertFalse($trigger->isConfigured());
        self::assertSame(0, $sent);
    }

    public function testStatusOrder(): void
    {
        self::assertSame('briefing', TaskStatus::next('open'));
        self::assertNull(TaskStatus::next('review'));
        self::assertNull(TaskStatus::next('published'));
        self::assertNull(TaskStatus::next('qa_failed'));
        self::assertNull(TaskStatus::previous('open'));
        self::assertSame('review', TaskStatus::previous('approved'));
        self::assertNull(TaskStatus::previous('publish_failed'));
    }

    public function testWorldSwitchIsOnlyOfferedWhenATargetIsSet(): void
    {
        self::assertSame('switching_erlebniswelt', TaskStatus::next('researching'));
        self::assertSame('creating', TaskStatus::next('researching', false));
        self::assertSame('switching_erlebniswelt', TaskStatus::previous('creating'));
        self::assertSame('researching', TaskStatus::previous('creating', false));
        // The skip never changes steps that are not next to the switch.
        self::assertSame('briefing', TaskStatus::next('open', false));
        self::assertSame('qa', TaskStatus::next('creating', false));
        self::assertSame('creating', TaskStatus::previous('qa', false));
    }

    public function testStepsShowProgressAndFailures(): void
    {
        $states = static fn (array $steps): array => array_column($steps, 'state', 'key');

        $researching = $states(TaskStatus::steps('researching', false));
        self::assertSame('done', $researching['briefing']);
        self::assertSame('current', $researching['researching']);
        self::assertSame('todo', $researching['creating']);
        self::assertArrayNotHasKey('switching_erlebniswelt', $researching);

        self::assertArrayHasKey('switching_erlebniswelt', $states(TaskStatus::steps('researching', true)));
        self::assertArrayHasKey('switching_erlebniswelt', $states(TaskStatus::steps('switching_erlebniswelt', false)));

        $qaFailed = $states(TaskStatus::steps('qa_failed', false));
        self::assertSame('failed', $qaFailed['qa']);
        self::assertSame('done', $qaFailed['creating']);
        self::assertSame('failed', $states(TaskStatus::steps('publish_failed', false))['approved']);

        self::assertSame(['done'], array_values(array_unique($states(TaskStatus::steps('published', false)))));
        self::assertSame(['todo'], array_values(array_unique($states(TaskStatus::steps('gibt_es_nicht', false)))));
    }
}
