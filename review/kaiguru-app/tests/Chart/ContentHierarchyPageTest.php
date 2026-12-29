<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\ContentPositionRepository;
use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Content-Hierarchie: neuester Messtag, Viewport-Filter und Seite gegen das echte Schema.
 */
final class ContentHierarchyPageTest extends WebTestCase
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
        // Isolated market so real rows of the CI database cannot disturb the numbers.
        $this->db->executeStatement("DELETE FROM demo.site_content_positions WHERE sales_channel = 'international'");
        $rows = [
            // old measurement, must not show up
            ['international', 'https://test.invalid/p/alt', 'Produkt', 'desktop', 'h1', 9999, '2026-11-01'],
            ['international', 'https://test.invalid/p/a', 'Produkt', 'desktop', 'h1', 443, '2026-12-01'],
            ['international', 'https://test.invalid/p/a', 'Produkt', 'desktop', 'faq', null, '2026-12-01'],
            ['international', 'https://test.invalid/p/b', 'Produkt', 'desktop', 'h1', 2500, '2026-12-01'],
            ['international', 'https://test.invalid/p/a', 'Produkt', 'mobile', 'h1', 600, '2026-12-01'],
        ];
        foreach ($rows as [$channel, $url, $type, $viewport, $element, $y, $day]) {
            $this->db->executeStatement(
                'INSERT INTO demo.site_content_positions
                    (sales_channel, url, page_type, viewport, element, y_position, page_height, viewport_height, measured_on)
                 VALUES (?, ?, ?, ?, ?, ?, 4800, 768, ?)',
                [$channel, $url, $type, $viewport, $element, $y, $day],
            );
        }
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testRepositoryReturnsOnlyTheLatestDayOfTheViewport(): void
    {
        $repo = static::getContainer()->get(ContentPositionRepository::class);

        $desktop = $repo->latest('demo', 'international', 'desktop');
        self::assertSame('2026-12-01', $desktop['measured_on']);
        self::assertSame(['https://test.invalid/p/a', 'https://test.invalid/p/a', 'https://test.invalid/p/b'], array_column($desktop['rows'], 'url'));
        $faq = array_values(array_filter($desktop['rows'], static fn (array $r): bool => 'faq' === $r['element']));
        self::assertNull($faq[0]['y']);
        self::assertSame(768, $faq[0]['viewport_height']);

        $mobile = $repo->latest('demo', 'international', 'mobile');
        self::assertCount(1, $mobile['rows']);
        self::assertSame(600, $mobile['rows'][0]['y']);

        self::assertSame(['measured_on' => null, 'rows' => []], $repo->latest('demo', 'at', 'mobile'));
    }

    public function testPageRendersForAdminAndIsReadableForViewer(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['admin']));
        $this->client->request('GET', '/content-hierarchy?tenant=demo&sales_channel=international&viewport=desktop');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('h1', 'Content-Hierarchie');
        self::assertSelectorTextContains('main', 'Produkt');
        self::assertSelectorTextContains('main', 'Messung vom 01.12.2026');
        self::assertSelectorTextContains('main', 'https://test.invalid/p/a');
        self::assertSelectorTextNotContains('main', 'https://test.invalid/p/alt');

        $this->client->request('GET', '/content-hierarchy?tenant=demo&sales_channel=at&viewport=mobile');
        self::assertResponseIsSuccessful();
        self::assertSelectorTextContains('main', 'noch keine Messwerte');

        $this->client->request('GET', '/content-hierarchy?tenant=demo&sales_channel=xx');
        self::assertResponseStatusCodeSame(400);
        $this->client->request('GET', '/content-hierarchy?tenant=demo&viewport=tablet');
        self::assertResponseStatusCodeSame(400);

        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'rev@example.test', null, ['demo'], ['viewer']));
        $this->client->request('GET', '/content-hierarchy?tenant=demo');
        self::assertResponseIsSuccessful();
    }
}
