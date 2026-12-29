<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\Period;
use App\Chart\TechnicalSeoRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Technisches SEO: Zählung der verwaisten Seiten, kaputte Links und die Seite selbst.
 */
final class TechnicalSeoPageTest extends WebTestCase
{
    private const CHANNEL = 'testmarkt';

    private KernelBrowser $client;
    private Connection $db;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");

        // One linked page, one orphan without a canonical, one orphan pointing to another page.
        foreach ([['/linked', 1, null], ['/orphan', null, null], ['/variant', null, 'https://test.invalid/linked']] as [$path, $depth, $canonical]) {
            $this->db->executeStatement(
                'INSERT INTO demo.site_pages (sales_channel, url, crawl_depth, canonical_url) VALUES (?, ?, ?, ?)',
                [self::CHANNEL, 'https://test.invalid'.$path, $depth, $canonical],
            );
        }
        $this->db->executeStatement(
            "INSERT INTO demo.site_broken_external_links (sales_channel, source_url, target_url, target_status) VALUES (?, 'https://test.invalid/linked', 'https://broken.invalid/', 404)",
            [self::CHANNEL],
        );
        $this->db->executeStatement(
            'INSERT INTO demo.site_orphan_history (date, sales_channel, orphan_total, orphan_actionable, orphan_gsc_known) VALUES (current_date - 1, ?, 2, 1, 0)',
            [self::CHANNEL],
        );
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testOnlyOrphansWithoutForeignCanonicalAreActionable(): void
    {
        $repository = static::getContainer()->get(TechnicalSeoRepository::class);
        $counts = $repository->orphanCounts('demo', self::CHANNEL);

        self::assertSame(3, $counts['pages']);
        self::assertSame(2, $counts['orphans']);
        self::assertSame(1, $counts['actionable']);
        self::assertSame(1, $counts['unhandled']);
        self::assertSame(0, $counts['in_progress']);
        self::assertSame(['https://test.invalid/orphan'], array_column($repository->orphanPages('demo', self::CHANNEL), 'url'));
        self::assertSame(['links' => 1, 'targets' => 1, 'sources' => 1], $repository->brokenLinkCounts('demo', self::CHANNEL));
        self::assertSame([2.0], array_values($repository->orphanHistory('demo', self::CHANNEL, Period::lastDays(7))['Verwaist gesamt']));
    }

    public function testPageRendersForViewerAndRejectsUnknownMarket(): void
    {
        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $crawler = $this->client->request('GET', '/technisches-seo?tenant=demo');
        self::assertResponseIsSuccessful();
        self::assertStringContainsString('https://broken.invalid/', $crawler->filter('main')->text());

        $this->client->request('GET', '/technisches-seo?tenant=demo&sales_channel=de');
        self::assertResponseIsSuccessful();
        $this->client->request('GET', '/technisches-seo?tenant=demo&sales_channel='.self::CHANNEL);
        self::assertResponseStatusCodeSame(400);
    }
}
