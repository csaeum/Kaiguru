<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\ImpactRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Wirkung: Optimierungen und lange nicht bearbeitete Seiten gegen das echte Schema.
 */
final class ImpactPageTest extends WebTestCase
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
        $this->db->executeStatement('DELETE FROM demo.shopware_pages');

        foreach (['/fresh', '/never'] as $i => $path) {
            $this->db->executeStatement(
                "INSERT INTO demo.shopware_pages (sales_channel, page_product_id, name, url, active) VALUES ('de', ?, ?, ?, true)",
                ['impact'.$i, 'Seite '.$path, 'https://test.invalid'.$path],
            );
        }
        $taskId = $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_tasks (task_type, cms_type, locale, url, status, created_at, published_at)
             VALUES ('product', 'shopware_product', 'de-DE', 'https://test.invalid/fresh', 'published', now() - interval '12 days', now() - interval '10 days') RETURNING id",
        );
        $this->db->executeStatement(
            "INSERT INTO demo_cf.content_optimizations (task_id, url, locale, cms_type, optimized_at) VALUES (?, 'https://test.invalid/fresh', 'de-DE', 'shopware_product', now() - interval '10 days')",
            [$taskId],
        );
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testRunningWindowIsListedButNotRated(): void
    {
        $repository = static::getContainer()->get(ImpactRepository::class);
        $latest = array_column($repository->latest('demo', 30), 'url');

        self::assertContains('https://test.invalid/fresh', $latest);
        self::assertNotContains('https://test.invalid/fresh', array_column($repository->best('demo', 30), 'url'));
        self::assertNotContains('https://test.invalid/fresh', array_column($repository->ineffective('demo', 30), 'url'));
        self::assertSame(['https://test.invalid/never'], array_column($repository->stalePages('demo'), 'url'));
        self::assertNotNull($repository->averageDays('demo'));
    }

    public function testCtrChangeIsInPercentagePointsAndFrenchMarketHasValues(): void
    {
        $url = 'https://test.invalid/fr';
        $this->db->executeStatement(
            "INSERT INTO demo_cf.content_optimizations (task_id, url, locale, cms_type, optimized_at)
             SELECT id, ?, 'fr-FR', 'shopware_product', now() - interval '40 days' FROM demo_cf.cf_tasks WHERE url = 'https://test.invalid/fresh'",
            [$url],
        );
        // CTR 1 % before, 1.25 % after.
        foreach ([[50, 100], [30, 125]] as [$daysAgo, $clicks]) {
            $this->db->executeStatement(
                "INSERT INTO demo.gsc_page_metrics (sales_channel, url, date, impressions, clicks, ctr, avg_position)
                 VALUES ('fr', ?, current_date - ?::int, 10000, ?, 0, 5)",
                [$url, $daysAgo, $clicks],
            );
        }

        $rows = array_column(static::getContainer()->get(ImpactRepository::class)->latest('demo', 30), null, 'url');

        self::assertEqualsWithDelta(0.25, (float) $rows[$url]['ctr_delta_pct_points'], 0.001);
    }

    public function testPageRendersForViewerAndRejectsUnknownWindow(): void
    {
        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $crawler = $this->client->request('GET', '/wirkung?tenant=demo&window=60');
        self::assertResponseIsSuccessful();
        self::assertStringContainsString('https://test.invalid/fresh', $crawler->filter('main')->text());

        $this->client->request('GET', '/wirkung?tenant=demo&window=45');
        self::assertResponseStatusCodeSame(400);
    }
}
