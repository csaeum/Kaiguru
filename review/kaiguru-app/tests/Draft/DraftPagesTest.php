<?php

declare(strict_types=1);

namespace App\Tests\Draft;

use App\Security\KaiguruUser;
use App\Tests\Support\GivesAgentPrerequisites;
use App\Tests\Support\RecordedRequests;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Entwürfe auf der Aufgabenseite gegen das echte Schema. n8n ist im Test durch eine Attrappe ersetzt.
 */
final class DraftPagesTest extends WebTestCase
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

    private function task(string $status = 'review', bool $social = false): int
    {
        $briefing = json_encode(['live_content' => ['shopware_fields' => ['metaTitle' => 'Alter Titel'], 'shopware_editor_slots' => ['s1' => '<p>Alt</p><script>alert(1)</script>']]], \JSON_THROW_ON_ERROR);

        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, status, task_type, erlebniswelt, briefing_data, create_social_posts, updated_at)
             VALUES ('demo', 't', 'shopware_product', 'de-DE', ?, 'product', 'Test-EW', ?, ?, now()) RETURNING id",
            [$status, $briefing, $social ? 'true' : 'false'],
        );
    }

    /**
     * @param array<string, string|null> $values
     */
    private function draft(int $task, array $values = []): int
    {
        $values += ['status' => 'draft', 'platform' => null, 'meta_title' => 'Neuer Titel', 'body' => '<p>Neu</p>', 'extra' => '{}', 'qa_notes' => null];

        return (int) $this->db->fetchOne(
            'INSERT INTO demo_cf.content_drafts (task_id, status, platform, meta_title, body, extra, qa_notes) VALUES (?, ?, ?, ?, ?, ?::jsonb, ?) RETURNING id',
            [$task, $values['status'], $values['platform'], $values['meta_title'], $values['body'], $values['extra'], $values['qa_notes']],
        );
    }

    private function field(string $key, string $format, string $storeAs, string $map, bool $protected = false): void
    {
        $this->db->executeStatement(
            "INSERT INTO demo_cf.field_templates (content_type, erlebniswelt, field_key, instruction, format, store_as, target_map, protected)
             VALUES ('product_page', 'Test-EW', ?, 'x', ?, ?, ?::jsonb, ?)",
            [$key, $format, $storeAs, $map, $protected ? 'true' : 'false'],
        );
    }

    private function token(int $task): string
    {
        return (string) $this->client->request('GET', '/tasks/'.$task)->filter('#workflow input[name=_token]')->attr('value');
    }

    private function draftValue(int $draft, string $column): mixed
    {
        return $this->db->fetchOne("SELECT {$column} FROM demo_cf.content_drafts WHERE id = ?", [$draft]);
    }

    private function taskStatus(int $task): mixed
    {
        return $this->db->fetchOne('SELECT status FROM demo_cf.cf_tasks WHERE id = ?', [$task]);
    }

    public function testUnbackedClaimsAreShownAboveTheTabs(): void
    {
        $task = $this->task();
        $this->draft($task, ['qa_notes' => "WARN Unbelegte Zusage, bitte prüfen: „garantierte Farbechtheit“\nQA bestanden"]);

        $box = $this->client->request('GET', '/tasks/'.$task)->filter('#claims');

        self::assertSame(['„garantierte Farbechtheit“'], $box->filter('li')->each(static fn ($li): string => $li->text()));
    }

    public function testApproveMovesTaskAndStartsAgentOnlyOnce(): void
    {
        $task = $this->task();
        $draft = $this->draft($task);
        $form = $this->client->request('GET', '/tasks/'.$task)->selectButton('Freigeben')->form();

        $this->client->submit($form);

        self::assertResponseRedirects('/tasks/'.$task.'?tenant=demo');
        self::assertSame('approved', $this->taskStatus($task));
        self::assertSame('approved', $this->draftValue($draft, 'status'));
        self::assertCount(1, $this->http->requests);

        $this->client->submit($form);

        self::assertCount(1, $this->http->requests);
        self::assertStringContainsString('nicht mehr offen', (string) $this->client->followRedirect()->filter('main')->text());
    }

    public function testRejectNeedsAReasonAndSendsTheTaskBack(): void
    {
        $task = $this->task();
        $draft = $this->draft($task);
        $token = $this->token($task);

        $this->client->request('POST', '/tasks/'.$task.'/drafts/'.$draft.'/reject', ['_token' => $token, 'rejection_reason' => '  ']);
        self::assertSame('draft', $this->draftValue($draft, 'status'));
        self::assertSame('review', $this->taskStatus($task));

        $this->client->request('POST', '/tasks/'.$task.'/drafts/'.$draft.'/reject', ['_token' => $token, 'rejection_reason' => 'zu kurz']);
        self::assertSame('rejected', $this->draftValue($draft, 'status'));
        self::assertSame('zu kurz', $this->draftValue($draft, 'rejection_reason'));
        self::assertSame('creating', $this->taskStatus($task));
        self::assertCount(1, $this->http->requests);
        self::assertStringContainsString('zu kurz', $this->client->followRedirect()->filter('#draft')->text());
    }

    public function testOutdatedDraftAndForeignTaskAreRefused(): void
    {
        $task = $this->task();
        $old = $this->draft($task);
        $this->draft($task);
        $other = $this->task();
        $token = $this->token($task);

        $this->client->request('POST', '/tasks/'.$task.'/drafts/'.$old.'/approve', ['_token' => $token]);
        self::assertSame('draft', $this->draftValue($old, 'status'));
        self::assertSame('review', $this->taskStatus($task));

        $this->client->request('POST', '/tasks/'.$other.'/drafts/'.$old.'/approve', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);

        $this->client->request('POST', '/tasks/'.$task.'/drafts/'.$old.'/approve', ['_token' => 'falsch']);
        self::assertResponseStatusCodeSame(403);
        self::assertSame([], $this->http->requests);
    }

    public function testTrashedTaskShowsDraftWithoutActions(): void
    {
        $task = $this->task();
        $draft = $this->draft($task);
        $this->field('meta_title', 'plaintext', 'meta_title', '{"kind":"native","field":"metaTitle"}');
        $token = $this->token($task);
        $this->db->executeStatement('UPDATE demo_cf.cf_tasks SET deleted_at = now() WHERE id = ?', [$task]);

        $crawler = $this->client->request('GET', '/tasks/'.$task);
        self::assertStringContainsString('Neuer Titel', $crawler->filter('#draft')->text());
        self::assertCount(0, $crawler->filter('#draft form, #fields form, #target-keyword form'));

        $this->client->request('POST', '/tasks/'.$task.'/drafts/'.$draft.'/approve', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);
        self::assertSame('draft', $this->draftValue($draft, 'status'));
    }

    public function testSocialApprovalLeavesTheTaskAlone(): void
    {
        $task = $this->task('review', true);
        $this->draft($task);
        $social = $this->draft($task, ['platform' => 'facebook', 'body' => 'Post-Text']);

        $crawler = $this->client->request('GET', '/tasks/'.$task);
        self::assertStringContainsString('Post-Text', $crawler->filter('#social')->text());
        $this->client->submit($crawler->selectButton('Facebook freigeben')->form());

        self::assertSame('approved', $this->draftValue($social, 'status'));
        self::assertSame('review', $this->taskStatus($task));
        self::assertSame([], $this->http->requests);
    }

    public function testSocialEditChangesOnlyItsFields(): void
    {
        $task = $this->task('review', true);
        $main = $this->draft($task);
        $social = $this->draft($task, ['platform' => 'pinterest', 'body' => 'alt']);
        $this->db->executeStatement("UPDATE demo_cf.content_drafts SET h1 = 'bleibt' WHERE id = ?", [$social]);

        $form = $this->client->request('GET', '/tasks/'.$task.'/drafts/'.$social.'/edit')->selectButton('Speichern')->form();
        $this->client->submit($form, ['meta_title' => 'Pin', 'body' => 'neu']);

        self::assertSame('neu', $this->draftValue($social, 'body'));
        self::assertSame('Pin', $this->draftValue($social, 'meta_title'));
        self::assertSame('bleibt', $this->draftValue($social, 'h1'));

        $this->client->request('GET', '/tasks/'.$task.'/drafts/'.$main.'/edit');
        self::assertResponseRedirects('/tasks/'.$task.'?tenant=demo#fields');

        $token = $this->token($task);
        $this->client->request('POST', '/tasks/'.$task.'/drafts/'.$social.'/save', ['_token' => $token, 'body' => 'x']);
        self::assertResponseStatusCodeSame(400);
        self::assertSame('neu', $this->draftValue($social, 'body'));
    }

    public function testFieldSaveWritesTheRightPlace(): void
    {
        $task = $this->task();
        $draft = $this->draft($task, ['extra' => '{"anderes":"bleibt"}']);
        $this->field('meta_title', 'plaintext', 'meta_title', '{"kind":"native","field":"metaTitle"}');
        $this->field('keywords', 'keywords', 'keywords', '{"kind":"draft_only"}');
        $this->field('highlights', 'pipe_list', 'extra', '{"kind":"customfield","text":"cf_h"}');
        $token = $this->token($task);
        $url = '/tasks/'.$task.'/drafts/'.$draft.'/fields/';

        $this->client->request('POST', $url.'meta_title', ['_token' => $token, 'value' => 'Von Hand']);
        self::assertResponseRedirects('/tasks/'.$task.'?tenant=demo#fields');
        self::assertSame('Von Hand', $this->draftValue($draft, 'meta_title'));

        $this->client->request('POST', $url.'keywords', ['_token' => $token, 'value' => 'a, b']);
        self::assertSame('{a,b}', $this->draftValue($draft, 'target_keywords'));

        $this->client->request('POST', $url.'highlights', ['_token' => $token, 'value' => 'x | y']);
        self::assertSame(['anderes' => 'bleibt', 'highlights' => ['x', 'y']], json_decode((string) $this->draftValue($draft, 'extra'), true, 8, \JSON_THROW_ON_ERROR));

        $this->client->request('POST', $url.'meta_title', ['_token' => $token, 'value' => '']);
        self::assertNull($this->draftValue($draft, 'meta_title'));
    }

    public function testFieldSaveRefusals(): void
    {
        $task = $this->task();
        $draft = $this->draft($task);
        $this->field('gesperrt', 'plaintext', 'extra', '{"kind":"customfield","text":"c"}', true);
        $this->field('meta_title', 'plaintext', 'meta_title', '{"kind":"native","field":"metaTitle"}');
        $token = $this->token($task);
        $url = '/tasks/'.$task.'/drafts/'.$draft.'/fields/';

        $this->client->request('POST', $url.'gesperrt', ['_token' => $token, 'value' => 'x']);
        self::assertResponseStatusCodeSame(403);

        $this->client->request('POST', $url.'gibt_es_nicht', ['_token' => $token, 'value' => 'x']);
        self::assertResponseStatusCodeSame(404);

        // A lost form field must never empty the draft.
        $this->client->request('POST', $url.'meta_title', ['_token' => $token]);
        self::assertResponseStatusCodeSame(400);
        self::assertSame('Neuer Titel', $this->draftValue($draft, 'meta_title'));
    }

    public function testFieldComparisonRendersHtmlOnlyInASandbox(): void
    {
        $task = $this->task();
        $this->draft($task, ['body' => '<p>Neu</p><script>alert(2)</script>']);
        $this->field('body', 'html', 'body', '{"kind":"editor_slot","slot_id":"s1"}');
        $this->field('meta_title', 'plaintext', 'meta_title', '{"kind":"native","field":"metaTitle"}');

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        $frames = $crawler->filter('[data-field=body] iframe');
        self::assertCount(2, $frames);
        foreach ($frames as $frame) {
            self::assertInstanceOf(\DOMElement::class, $frame);
            self::assertSame('', $frame->getAttribute('sandbox'));
            self::assertStringContainsString("default-src 'none'", $frame->getAttribute('srcdoc'));
        }
        self::assertCount(0, $crawler->filter('main script'));
        self::assertStringContainsString('Alter Titel', $crawler->filter('[data-field=meta_title]')->text());
        self::assertSame('Neuer Titel', $crawler->filter('[data-field=meta_title] input[name=value]')->attr('value'));
    }

    public function testQaHistoryAndTargetKeyword(): void
    {
        $task = $this->task('qa');
        $this->draft($task, ['qa_notes' => "FAIL: zu kurz\nWARN: Hinweis\n"]);
        $this->db->executeStatement("UPDATE demo_cf.cf_tasks SET status = 'review' WHERE id = ?", [$task]);

        $crawler = $this->client->request('GET', '/tasks/'.$task);
        self::assertCount(2, $crawler->filter('#qa li'));
        self::assertStringContainsString('Review', $crawler->filter('#status-history')->text());

        $this->client->submit($crawler->filter('#target-keyword')->selectButton('Speichern')->form(), ['target_keyword' => ' stahl ']);
        self::assertSame('stahl', $this->db->fetchOne('SELECT target_keyword FROM demo_cf.cf_tasks WHERE id = ?', [$task]));
    }

    public function testTaskWithoutDraftOrCompatibleTypeStillRenders(): void
    {
        $task = (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_tasks (tenant, title, cms_type, locale, status, updated_at) VALUES ('demo', 't', 'sulu_page', 'de-DE', 'open', now()) RETURNING id",
        );

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('Noch kein Entwurf', $crawler->filter('#draft')->text());
        self::assertCount(0, $crawler->filter('#fields'));
    }
}
