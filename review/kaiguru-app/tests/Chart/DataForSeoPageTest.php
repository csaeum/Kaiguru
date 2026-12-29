<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\DataForSeoChartRepository;
use App\Chart\Period;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * DataForSEO-Seite: alle Abfragen gegen das echte Schema und die Seite selbst.
 */
final class DataForSeoPageTest extends WebTestCase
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
        $repo = static::getContainer()->get(DataForSeoChartRepository::class);

        // A syntax or permission error would throw; the tables may legitimately be empty here.
        $repo->visibility('demo', 'de', Period::lastDays(180));
        $repo->rankings('demo', 'de');
        self::assertSame(['new', 'up', 'down'], array_keys($repo->movement('demo', 'de')));
        $repo->competitorKeywords('demo', 'de');
        $repo->backlinks('demo', 'referring_domains', Period::lastDays(730));
        $repo->backlinks('demo', 'backlinks', Period::lastDays(730));
        $repo->backlinkFlow('demo', Period::lastDays(730));
        foreach (array_keys(DataForSeoChartRepository::GAP_BANDS) as $band) {
            $repo->gaps('demo', 'de', $band, Period::lastDays(180));
        }
    }

    public function testGapsFollowTheChosenBand(): void
    {
        $this->db->executeStatement("DELETE FROM demo.dataforseo_keyword_gap_index WHERE sales_channel = 'ch' AND date = current_date - 1");
        $this->db->executeStatement(
            "INSERT INTO demo.dataforseo_keyword_gap_index (sales_channel, date, gap_count_top10, gap_count_top20, gap_count_top50, gap_count_all) VALUES ('ch', current_date - 1, 1, 2, 3, 4)",
        );
        $repo = static::getContainer()->get(DataForSeoChartRepository::class);
        $day = (new \DateTimeImmutable('-1 day'))->format('Y-m-d');

        self::assertSame(1.0, $repo->gaps('demo', 'ch', 'top10', Period::lastDays(30))[$day]);
        self::assertSame(4.0, $repo->gaps('demo', 'ch', 'all', Period::lastDays(30))[$day]);
        self::assertSame(1.0, $repo->gaps('demo', 'ch', 'x; DROP TABLE a', Period::lastDays(30))[$day], 'Unbekannte Schwelle fällt auf top10 zurück.');
    }

    public function testPageRendersForAdminAndRejectsBadInput(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/dataforseo?tenant=demo&gap_band=top50');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'DataForSEO');

        $this->client->request('GET', '/dataforseo?tenant=demo&gap_band=evil');
        self::assertResponseStatusCodeSame(400);
        $this->client->request('GET', '/dataforseo?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/dataforseo?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
