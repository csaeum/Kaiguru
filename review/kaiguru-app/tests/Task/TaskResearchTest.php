<?php

declare(strict_types=1);

namespace App\Tests\Task;

use App\Security\KaiguruUser;
use App\Tests\Support\GivesAgentPrerequisites;
use App\Tests\Support\RecordedRequests;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Briefing, Recherche, Backups und Erlebniswelt auf der Aufgabenseite. Agent 5 ist durch eine Attrappe ersetzt.
 */
final class TaskResearchTest extends WebTestCase
{
    use GivesAgentPrerequisites;

    private const AGENT5 = 'https://agent5.test';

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

    /**
     * @param array<mixed>|null $briefing
     * @param array<mixed>|null $research
     */
    private function task(string $status = 'review', string $cmsType = 'shopware_product', ?string $cmsId = 'abc', ?array $briefing = null, ?array $research = null): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_tasks (tenant, title, url, cms_type, cms_id, locale, status, briefing_data, seo_research_data, updated_at)
             VALUES ('demo', 't', 'https://shop.test/a', ?, ?, 'de-DE', ?, ?, ?, now()) RETURNING id",
            [$cmsType, $cmsId, $status, null === $briefing ? null : json_encode($briefing, \JSON_THROW_ON_ERROR), null === $research ? null : json_encode($research, \JSON_THROW_ON_ERROR)],
        );
    }

    private function backup(int $task, ?string $restoredAt = null): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.content_backups (task_id, url, locale, cms_type, backup_data, backup_reason, restored_at)
             VALUES (?, 'https://shop.test/a', 'de-DE', 'shopware_product', '{}', 'vor dem Schreiben', ?) RETURNING id",
            [$task, $restoredAt],
        );
    }

    private function token(int $task): string
    {
        return (string) $this->client->request('GET', '/tasks/'.$task)->filter('#workflow input[name=_token]')->attr('value');
    }

    public function testBriefingShowsLiveContentWithoutRenderingIt(): void
    {
        $task = $this->task(briefing: [
            'live_content' => [
                'http_status' => 200,
                'title' => 'Seitentitel',
                'headings' => [['level' => 'h1', 'text' => 'Kopf']],
                'body_text' => '<script>alert(1)</script>Inhalt',
                'pdf_texts' => [['url' => 'https://shop.test/x/datenblatt.pdf', 'text' => 'PDF-Text'], ['filename' => 'kaputt.pdf', 'error' => 'zu groß']],
            ],
            'seo_context' => ['primary_keyword' => 'stahl', 'reason' => 'striking_distance', 'ctr' => 0.015, 'matomo' => ['avg_visits' => 4.4], 'all_keywords' => [['keyword' => 'walstahl', 'position' => 7.5, 'impressions' => 10, 'ctr' => null]]],
            'custom_prompt' => 'Bitte kurz',
        ]);

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        self::assertResponseIsSuccessful();
        $text = $crawler->filter('#briefing')->text();
        foreach (['Seitentitel', 'HTTP 200', 'H1', 'Kopf', '<script>alert(1)</script>Inhalt', 'datenblatt.pdf', 'zu groß', 'walstahl', '1,5 %', 'Bitte kurz'] as $expected) {
            self::assertStringContainsString($expected, $text);
        }
        self::assertCount(0, $crawler->filter('#briefing script'));
    }

    public function testBriefingShowsMaintainedProductData(): void
    {
        $task = $this->task(briefing: [
            'live_content' => ['http_status' => 200],
            'product_data' => [
                'notes' => '<b>Nur Vollrind</b>',
                'image_urls' => ['https://shop.test/bild.jpg'],
                'pdf_paths' => ['https://shop.test/a.pdf', 'intern.pdf'],
                'pdf_texts' => [
                    ['url' => 'https://shop.test/a.pdf', 'filename' => 'a.pdf', 'text' => 'Datenblatt'],
                    ['url' => 'intern.pdf', 'error' => 'URL nicht erlaubt'],
                ],
            ],
        ]);

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        self::assertResponseIsSuccessful();
        $text = $crawler->filter('#briefing')->text();
        foreach (['<b>Nur Vollrind</b>', 'https://shop.test/bild.jpg', 'a.pdf', 'Datenblatt', 'intern.pdf', 'URL nicht erlaubt'] as $expected) {
            self::assertStringContainsString($expected, $text);
        }
        self::assertCount(0, $crawler->filter('#briefing b'));
    }

    public function testResearchToleratesOldAndPartialData(): void
    {
        $task = $this->task(research: [
            'primary_keyword' => ['keyword' => 'stahl', 'position' => null, 'ctr' => null],
            'primary_keyword_source' => 'gsc',
            'keyword_warning' => 'Achtung',
            'striking_distance' => [['keyword' => 'sd', 'position' => 12, 'impressions' => 3, 'ctr' => 0.1]],
            'longtail_cluster' => [['keyword' => 'lang']],
            'dataforseo_keywords' => [['keyword' => 'dfs', 'competition' => 0.5, 'cpc' => 1.2, 'is_new' => true], ['keyword' => 'leer']],
            'term_context' => [['term' => 'Chrom', 'context' => 'Glattstahl', 'source_url' => 'javascript:alert(1)', 'source_label' => 'Böse']],
            'content_gap_synthesis' => ['eigene_wortanzahl' => 100, 'fehlende_unterthemen' => ['Pflege']],
            'competitors_note' => 'Nur wenige',
            'competitors' => [
                ['competitor' => 'a.test', 'url' => 'https://a.test/', 'position' => 2, 'priority' => 'serp', 'gap_analysis' => ['seitentyp' => 'Kategorie', 'gefundene_unterthemen' => ['X'], 'semantisches_feld' => null]],
                ['competitor' => 'b.test', 'url' => 'javascript:alert(2)', 'crawl_error' => 'Zeitüberschreitung'],
            ],
        ]);

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        self::assertResponseIsSuccessful();
        $text = $crawler->filter('#research')->text();
        foreach (['stahl', 'Search Console', 'Achtung', 'sd', 'lang', 'dfs', '50 %', '1,20', 'neu', 'Chrom', 'Pflege', 'Nur wenige', 'Kategorie', 'Zeitüberschreitung'] as $expected) {
            self::assertStringContainsString($expected, $text);
        }
        self::assertCount(0, $crawler->filter('#research a[href^="javascript"]'));
        self::assertCount(1, $crawler->filter('#research a[href="https://a.test/"]'));
    }

    public function testEmptyResearchValuesDoNotBreakThePage(): void
    {
        $task = $this->task(briefing: ['live_content' => null, 'seo_context' => null], research: ['competitors' => null, 'primary_keyword' => null]);

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        self::assertResponseIsSuccessful();
        self::assertCount(0, $crawler->filter('#briefing'));
    }

    public function testRestoreCallsAgent5OnlyForAnOpenBackupOfThisTask(): void
    {
        $task = $this->task();
        $open = $this->backup($task);
        $done = $this->backup($task, '2026-01-01 00:00:00');
        $foreign = $this->backup($this->task());
        $token = $this->token($task);
        $this->http->body = '{"status":"accepted"}';

        $this->client->request('POST', '/tasks/'.$task.'/backups/'.$foreign.'/restore', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);
        $this->client->request('POST', '/tasks/'.$task.'/backups/'.$done.'/restore', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);
        $this->client->request('POST', '/tasks/'.$task.'/backups/'.$open.'/restore', ['_token' => 'falsch']);
        self::assertResponseStatusCodeSame(403);
        self::assertSame([], $this->http->requests);

        $this->client->request('POST', '/tasks/'.$task.'/backups/'.$open.'/restore', ['_token' => $token]);

        self::assertResponseRedirects('/tasks/'.$task.'?tenant=demo');
        self::assertSame([self::AGENT5.'/restore/'.$open], array_column($this->http->requests, 'url'));
        self::assertStringContainsString('gestartet', $this->client->followRedirect()->filter('main')->text());
    }

    public function testRestoreFailureIsReported(): void
    {
        $task = $this->task();
        $backup = $this->backup($task);
        $token = $this->token($task);
        $this->http->status = 500;

        $this->client->request('POST', '/tasks/'.$task.'/backups/'.$backup.'/restore', ['_token' => $token]);

        self::assertStringContainsString('nicht gestartet', $this->client->followRedirect()->filter('main')->text());
    }

    public function testRestoreIsRefusedForATrashedTask(): void
    {
        $task = $this->task();
        $backup = $this->backup($task);
        $token = $this->token($task);
        $this->db->executeStatement('UPDATE demo_cf.cf_tasks SET deleted_at = now() WHERE id = ?', [$task]);

        $crawler = $this->client->request('GET', '/tasks/'.$task);
        self::assertCount(0, $crawler->filter('[data-backup] form'));

        $this->client->request('POST', '/tasks/'.$task.'/backups/'.$backup.'/restore', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);
        self::assertSame([], $this->http->requests);
    }

    public function testBackupAndOptimizationListing(): void
    {
        $task = $this->task();
        $this->backup($task);
        $this->backup($task, '2026-01-02 03:04:00');
        $this->db->executeStatement(
            "INSERT INTO demo_cf.content_optimizations (task_id, url, locale, cms_type, fields_changed, position_before) VALUES (?, 'https://shop.test/a', 'de-DE', 'shopware_product', ARRAY['body','h1'], 8.5)",
            [$task],
        );

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        self::assertCount(1, $crawler->filter('[data-backup] form'));
        self::assertStringContainsString('02.01.2026', $crawler->filter('#history')->text());
        self::assertStringContainsString('body, h1', $crawler->filter('#history')->text());
        self::assertStringContainsString('8.5', $crawler->filter('#history')->text());
    }

    public function testDiscoverReportsResultAndFailure(): void
    {
        $task = $this->task();
        $token = $this->token($task);
        $this->http->body = '{"erlebniswelt":"Test","total":5,"active":3,"protected":1}';

        $this->client->request('POST', '/tasks/'.$task.'/discover', ['_token' => $token]);

        self::assertSame([self::AGENT5.'/discover'], array_column($this->http->requests, 'url'));
        self::assertStringContainsString('Felder erkannt: 5, davon aktiv 3 und gesperrt 1', $this->client->followRedirect()->filter('main')->text());

        $this->http->status = 500;
        $this->client->request('POST', '/tasks/'.$task.'/discover', ['_token' => $token]);
        self::assertStringContainsString('nicht erkannt werden', $this->client->followRedirect()->filter('main')->text());
    }

    public function testErlebniswechselAcceptsOnlyKnownPages(): void
    {
        $task = $this->task('open');
        $this->http->body = '[{"id":"p1","name":"Layout A"},{"broken":true}]';

        $crawler = $this->client->request('GET', '/tasks/'.$task);
        self::assertSame('Layout A', $crawler->filter('#erlebniswelt option[value=p1]')->text());
        self::assertCount(2, $crawler->filter('#erlebniswelt option'));
        $token = (string) $crawler->filter('#workflow input[name=_token]')->attr('value');

        $this->client->request('POST', '/tasks/'.$task.'/target-erlebniswelt', ['_token' => $token, 'target_erlebniswelt' => 'erfunden']);
        self::assertNull($this->db->fetchOne('SELECT target_erlebniswelt FROM demo_cf.cf_tasks WHERE id = ?', [$task]));

        $this->client->request('POST', '/tasks/'.$task.'/target-erlebniswelt', ['_token' => $token, 'target_erlebniswelt' => 'p1']);
        self::assertSame('p1', $this->db->fetchOne('SELECT target_erlebniswelt FROM demo_cf.cf_tasks WHERE id = ?', [$task]));

        $this->client->request('POST', '/tasks/'.$task.'/target-erlebniswelt', ['_token' => $token, 'target_erlebniswelt' => '']);
        self::assertNull($this->db->fetchOne('SELECT target_erlebniswelt FROM demo_cf.cf_tasks WHERE id = ?', [$task]));
    }

    public function testAgent5OutageDoesNotBreakThePage(): void
    {
        $task = $this->task('open');
        $this->http->status = 500;

        $crawler = $this->client->request('GET', '/tasks/'.$task);

        self::assertResponseIsSuccessful();
        self::assertCount(0, $crawler->filter('#erlebniswelt select'));
    }

    public function testSwitchIsOfferedOnlyWhileUseful(): void
    {
        $this->http->body = '[{"id":"p1","name":"A"}]';

        foreach ([['review', 'shopware_product', 'abc'], ['open', 'shopware_blog', 'abc']] as [$status, $type, $id]) {
            $crawler = $this->client->request('GET', '/tasks/'.$this->task($status, $type, $id));
            self::assertCount(1, $crawler->filter('#erlebniswelt'));
            self::assertCount(0, $crawler->filter('#erlebniswelt select'));
        }

        self::assertCount(0, $this->client->request('GET', '/tasks/'.$this->task('open', 'shopware_product', null))->filter('#erlebniswelt'));
        self::assertSame([], $this->http->requests);
    }
}
