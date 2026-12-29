<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\Period;
use App\Chart\VisibilityCompareRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Sichtbarkeits-Vergleich: Abfragen gegen das echte Schema und die Seite selbst.
 */
final class VisibilityComparePageTest extends WebTestCase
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
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testEveryQueryRunsAgainstTheSchema(): void
    {
        $repo = static::getContainer()->get(VisibilityCompareRepository::class);
        $period = Period::lastDays(180);

        // A syntax or permission error would throw; the tables may legitimately be empty here.
        $repo->etv('demo', 'de', $period);
        foreach (VisibilityCompareRepository::BASES as $basis) {
            $repo->latest('demo', $basis, 'de');
            $repo->ownSeries('demo', 'de', $basis, $period);
            $repo->competitorSeries('demo', 1, $basis, $period);
        }
        $this->expectNotToPerformAssertions();
    }

    public function testCompetitorSeriesFollowsTheBasis(): void
    {
        $this->db->executeStatement("INSERT INTO demo.dataforseo_competitor_sources (sales_channel, competitor, base_url, keyword_limit, active) VALUES ('de', 'testwettbewerb.invalid', 'https://testwettbewerb.invalid', 10, true)");
        $id = (int) $this->db->fetchOne("SELECT id FROM demo.dataforseo_competitor_sources WHERE competitor = 'testwettbewerb.invalid'");
        $this->db->executeStatement(
            'INSERT INTO demo.dataforseo_competitor_visibility_index (competitor_id, date, keyword_count_current, visibility_score_current, keyword_count_potential, visibility_score_potential, new_keyword_count)
             VALUES (?, current_date - 1, 5, 11.5, 9, 22.5, 2)',
            [$id],
        );
        $repo = static::getContainer()->get(VisibilityCompareRepository::class);

        self::assertArrayHasKey($id, $repo->competitors('demo', 'de'));
        self::assertSame(11.5, $repo->competitorSeries('demo', $id, 'current', Period::lastDays(30))[0]['score']);
        self::assertSame(22.5, $repo->competitorSeries('demo', $id, 'potential', Period::lastDays(30))[0]['score']);
        $mine = array_values(array_filter($repo->latest('demo', 'potential', 'de'), static fn (array $r): bool => 'testwettbewerb.invalid (de)' === $r['domain']));
        self::assertSame(9, $mine[0]['keywords']);
    }

    public function testOtherMarketsAreNotMixedIn(): void
    {
        $this->db->executeStatement("INSERT INTO demo.dataforseo_competitor_sources (sales_channel, competitor, base_url, keyword_limit, active) VALUES ('at', 'nur-at.invalid', 'https://nur-at.invalid', 10, true)");
        $this->db->executeStatement("INSERT INTO demo.dataforseo_competitor_sources (sales_channel, competitor, base_url, keyword_limit, active) VALUES ('de', 'nur-de.invalid', 'https://nur-de.invalid', 10, true)");
        $repo = static::getContainer()->get(VisibilityCompareRepository::class);

        $de = implode('|', $repo->competitors('demo', 'de'));
        self::assertStringContainsString('nur-de.invalid', $de);
        self::assertStringNotContainsString('nur-at.invalid', $de);
        self::assertStringContainsString('nur-at.invalid', implode('|', $repo->competitors('demo', 'at')));
    }

    public function testPageRendersForAdminAndRejectsBadInput(): void
    {
        $this->db->executeStatement("INSERT INTO demo.dataforseo_competitor_sources (sales_channel, competitor, base_url, keyword_limit, active) VALUES ('de', 'seitentest.invalid', 'https://seitentest.invalid', 10, true)");
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/sichtbarkeit-vergleich?tenant=demo&basis=potential');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Sichtbarkeits-Vergleich');

        foreach (['basis=evil', 'sales_channel=xx', 'competitor=999999', 'range=45'] as $query) {
            $this->client->request('GET', '/sichtbarkeit-vergleich?tenant=demo&'.$query);
            self::assertResponseStatusCodeSame(400, $query);
        }

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/sichtbarkeit-vergleich?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
