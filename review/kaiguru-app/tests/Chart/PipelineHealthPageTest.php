<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\PipelineHealthRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Pipeline-Gesundheit: Sortierung der Jobs, Fehler je Agent und die Seite selbst.
 */
final class PipelineHealthPageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM shared.cf_cron_status WHERE job_name LIKE 'test-health-%'");
        $this->db->executeStatement("INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, finished_at, last_error) VALUES ('test-health-ok', 'Test OK', '0 0 1 * * *', 'success', now(), NULL)");
        $this->db->executeStatement("INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, finished_at, last_error) VALUES ('test-health-bad', 'Test Fehler', '0 0 2 * * *', 'error', now(), 'boom-xyz')");
        $this->db->executeStatement("DELETE FROM demo_cf.agent_errors WHERE agent = 'test-agent'");
        $this->db->executeStatement("INSERT INTO demo_cf.agent_errors (agent, error_message, created_at) VALUES ('test-agent', 'agent-boom-xyz', now() - interval '1 day')");
        $this->db->executeStatement("INSERT INTO demo_cf.agent_errors (agent, error_message, created_at) VALUES ('test-agent', 'alt', now() - interval '20 days')");
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testFailedJobsComeFirst(): void
    {
        $jobs = static::getContainer()->get(PipelineHealthRepository::class)->jobs();
        $names = array_column($jobs, 'job');

        self::assertLessThan(array_search('test-health-ok', $names, true), array_search('test-health-bad', $names, true));
    }

    public function testAgentErrorsRespectTheWindow(): void
    {
        $repo = static::getContainer()->get(PipelineHealthRepository::class);
        $count = static fn (array $rows): int => array_sum(array_column(array_filter($rows, static fn (array $r): bool => 'test-agent' === $r['agent']), 'errors'));

        self::assertSame(1, $count($repo->errorsByAgent('demo', 7)));
        self::assertSame(2, $count($repo->errorsByAgent('demo', 30)));
    }

    public function testPageRendersForAdminAndIsClosedForMainUser(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/pipeline-gesundheit?tenant=demo');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Pipeline-Gesundheit');
        self::assertSelectorTextContains('main', 'boom-xyz');
        self::assertSelectorTextContains('main', 'agent-boom-xyz');

        $this->client->request('GET', '/pipeline-gesundheit?tenant=demo&window=5');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['main_user']));
        $this->client->request('GET', '/pipeline-gesundheit?tenant=demo');
        self::assertResponseStatusCodeSame(403);
    }

    public function testPageShowsNextRunAndTheWorkflowSections(): void
    {
        $this->client->loginUser(new \App\Security\KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $crawler = $this->client->request('GET', '/pipeline-gesundheit?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('Nächster Lauf', $crawler->text());
        self::assertMatchesRegularExpression('/\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}/', $crawler->filter('tr:contains("Test OK")')->text());
        self::assertStringContainsString('n8n-Läufe', $crawler->text());
        self::assertStringContainsString('Dify-Läufe', $crawler->text());
        self::assertStringContainsString('Nicht eingerichtet', $crawler->text());
    }
}
