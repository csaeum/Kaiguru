<?php

declare(strict_types=1);

namespace App\Tests\DataForSeo;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Kosten-Seite gegen das echte Schema.
 */
final class DataForSeoCostPageTest extends WebTestCase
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
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('anderer', 'A') ON CONFLICT DO NOTHING");
        $this->db->executeStatement("DELETE FROM shared.dataforseo_api_costs WHERE tenant_slug IN ('demo', 'anderer')");
        $this->loginAs('admin');
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function loginAs(string $role): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], [$role]));
    }

    private function cost(string $tenant, string $type, string $usd, string $when = 'now()', bool $estimated = false): void
    {
        $this->db->executeStatement(
            "INSERT INTO shared.dataforseo_api_costs (tenant_slug, call_type, cost_usd, eur_rate, cost_eur, called_at, eur_rate_estimated)
             VALUES (?, ?, ?, 0.9, ?, {$when}, ?)",
            [$tenant, $type, $usd, (float) $usd * 0.9, $estimated],
            [4 => ParameterType::BOOLEAN],
        );
    }

    public function testPageGroupsByDayAndSumsOnlyTheActiveTenant(): void
    {
        $this->cost('demo', 'keyword_ranking', '1.0000');
        $this->cost('demo', 'keyword_ranking', '2.0000');
        $this->cost('demo', 'ai_visibility', '4.0000');
        $this->cost('anderer', 'ai_visibility', '99.0000');

        $crawler = $this->client->request('GET', '/dataforseo/kosten?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('7,00 $', $crawler->filter('p.rounded')->text());
        self::assertStringContainsString('Keyword-Ranking (eigene Domains)', $crawler->text());
        self::assertStringContainsString('KI-Sichtbarkeit', $crawler->text());
        self::assertStringNotContainsString('99,00', $crawler->text());
    }

    public function testPeriodLimitsTheDaysShown(): void
    {
        $this->cost('demo', 'keyword_ranking', '1.0000', "now() - interval '40 days'");

        $this->client->request('GET', '/dataforseo/kosten?tenant=demo&days=30');
        self::assertSelectorTextContains('main, body', 'keine kostenpflichtigen Abfragen');

        $this->client->request('GET', '/dataforseo/kosten?tenant=demo&days=90');
        self::assertSelectorTextContains('body', '1,00 $');
    }

    public function testMarksEstimatedRatesAndKnowsUnknownCallTypes(): void
    {
        $this->cost('demo', 'neuer_typ_xyz', '1.0000', 'now()', true);

        $crawler = $this->client->request('GET', '/dataforseo/kosten?tenant=demo');

        self::assertStringContainsString('neuer_typ_xyz', $crawler->text());
        self::assertSelectorExists('td[title^="Kurs geschätzt"]');
    }

    public function testUnknownPeriodAndNonAdminAreRefused(): void
    {
        $this->client->request('GET', '/dataforseo/kosten?tenant=demo&days=5');
        self::assertResponseStatusCodeSame(400);

        $this->loginAs('main_user');
        $this->client->request('GET', '/dataforseo/kosten?tenant=demo');
        self::assertResponseStatusCodeSame(403);
    }
}
