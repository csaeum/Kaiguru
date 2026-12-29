<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\MatomoChartRepository;
use App\Chart\Period;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Matomo-Seite: Abfragen gegen das echte Schema und die Seite selbst.
 */
final class MatomoPageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo.matomo_ai_referrals WHERE assistant_name = 'TestBot'");
        $this->db->executeStatement("DELETE FROM demo.matomo_ai_chatbot_requests WHERE chatbot_name = 'TestBot'");
        $this->db->executeStatement("DELETE FROM demo.matomo_page_conversions WHERE url LIKE 'https://test.invalid/%'");
        foreach ([1, 2] as $ago) {
            $this->db->executeStatement(
                "INSERT INTO demo.matomo_ai_referrals (sales_channel, idsite, date, assistant_name, nb_visits, nb_actions) VALUES ('de', 1, current_date - ?::int, 'TestBot', 5, 7)",
                [$ago],
            );
        }
        $this->db->executeStatement(
            "INSERT INTO demo.matomo_ai_chatbot_requests (sales_channel, idsite, date, chatbot_name, page_url, requests) VALUES ('de', 1, current_date - 1, 'TestBot', 'https://test.invalid/p', 9)",
        );
        $this->db->executeStatement(
            "INSERT INTO demo.matomo_page_conversions (sales_channel, idsite, url, date, goal_id, conversions, revenue) VALUES ('de', 1, 'https://test.invalid/p', current_date - 1, 'ecommerceOrder', 3, 12.5)",
        );
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testReferralsAreGroupedPerAssistantAndDay(): void
    {
        $referrals = static::getContainer()->get(MatomoChartRepository::class)->aiReferrals('demo', 'de', Period::lastDays(90));

        self::assertCount(2, $referrals['TestBot']);
        self::assertSame(5.0, $referrals['TestBot'][(new \DateTimeImmutable('-1 day'))->format('Y-m-d')]);
    }

    public function testChatbotAndPageConversionTables(): void
    {
        $repo = static::getContainer()->get(MatomoChartRepository::class);

        $pages = array_values(array_filter($repo->chatbotPages('demo', 'de', Period::lastDays(90)), static fn (array $r): bool => 'TestBot' === $r['chatbot']));
        self::assertSame(9, $pages[0]['requests']);

        $conversions = array_values(array_filter($repo->pageConversions('demo', 'de', Period::lastDays(90)), static fn (array $r): bool => 'https://test.invalid/p' === $r['url']));
        self::assertSame(3, $conversions[0]['conversions']);
        self::assertSame(12.5, $conversions[0]['revenue']);
    }

    public function testPageRendersForAdminAndIsReadableForViewer(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $crawler = $this->client->request('GET', '/matomo?tenant=demo');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Matomo');
        self::assertStringContainsString('TestBot', $crawler->filter('main')->text());

        $this->client->request('GET', '/matomo?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/matomo?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
