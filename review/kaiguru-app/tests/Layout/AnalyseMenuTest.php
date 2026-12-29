<?php

declare(strict_types=1);

namespace App\Tests\Layout;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use PHPUnit\Framework\Attributes\DataProvider;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;
use Symfony\Component\DomCrawler\Crawler;
use Symfony\Component\Routing\RouterInterface;

/**
 * Das Analyse-Menü: "Analyse" ist nur ein Trenner, darunter stehen die drei Gruppen Auswertungen, Tools und
 * KI-Analysen. Die Seiten selbst bleiben unverändert, geprüft wird nur, dass jede in genau der richtigen Gruppe liegt.
 */
final class AnalyseMenuTest extends WebTestCase
{
    /** Gruppe => Routen, in der Reihenfolge des Menüs. */
    private const GROUPS = [
        'Auswertungen' => ['channel_correlation', 'visibility_compare', 'content_cluster', 'content_hierarchy', 'structured_data', 'crawl_export', 'technical_seo', 'impact'],
        'Tools' => [
            'search_console', 'matomo', 'shopware',
            'ads', 'ads_campaigns', 'ads_keywords', 'ads_overlap',
            'dataforseo', 'dataforseo_keywords', 'dataforseo_gaps', 'dataforseo_backlinks', 'dataforseo_lost', 'dataforseo_ideas',
        ],
        'KI-Analysen' => ['search_console_ai', 'dataforseo_ai'],
    ];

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

    /**
     * @return iterable<string, array{string}>
     */
    public static function levels(): iterable
    {
        yield 'Nur-Lesen' => ['viewer'];
        yield 'User' => ['main_user'];
        yield 'Projekt-Admin' => ['project_admin'];
        yield 'Hauptadmin' => ['admin'];
    }

    #[DataProvider('levels')]
    public function testAnalyseIsAPlainLabelAndThreeGroupsFollow(string $level): void
    {
        $crawler = $this->open($level);

        self::assertSame('Analyse', trim($crawler->filter('nav .rail-section')->text()));
        self::assertCount(0, $crawler->filter('nav a.rail-item[title="Analyse"]'), '„Analyse“ ist ein Trenner und kein Menüpunkt mehr.');
        foreach (array_keys(self::GROUPS) as $group) {
            self::assertCount(1, $crawler->filter(\sprintf('nav a.rail-item[title="%s"]', $group)), $group.' fehlt im Menü.');
        }
        self::assertStringNotContainsString('(folgt)', $crawler->filter('nav')->text());
    }

    #[DataProvider('levels')]
    public function testEveryGroupHoldsExactlyItsPages(string $level): void
    {
        $crawler = $this->open($level);

        foreach (self::GROUPS as $group => $routes) {
            $expected = array_map($this->path(...), $routes);
            // Only the main admin sees the costs, in the group of the DataForSEO pages.
            if ('Tools' === $group && 'admin' === $level) {
                $expected[] = $this->path('dataforseo_costs');
            }
            self::assertSame($expected, $this->hrefs($crawler, $group), $group.' (Stufe '.$level.')');
        }
    }

    #[DataProvider('levels')]
    public function testProviderHeadingsStructureTheToolsGroupWithoutPrefixes(string $level): void
    {
        $crawler = $this->open($level);
        $texts = $crawler->filterXPath('//nav//a[@title="Tools"]/following-sibling::ul//li')->each(
            static fn (Crawler $item): string => trim($item->text()),
        );

        foreach (['Google Ads', 'DataForSEO'] as $heading) {
            self::assertContains($heading, $texts, 'Überschrift '.$heading.' fehlt.');
        }
        // The heading carries the provider, so the entries below it no longer repeat it.
        self::assertNotContains('DataForSEO: Keywords', $texts);
        self::assertNotContains('Google Ads: Kampagnen', $texts);
        // The headings are labels, never links.
        self::assertCount(0, $crawler->filterXPath('//nav//a[@title="Tools"]/following-sibling::ul//a[normalize-space(.)="Google Ads"]'));
    }

    public function testCostsAreOnlyVisibleForTheMainAdmin(): void
    {
        foreach (['viewer', 'main_user', 'project_admin'] as $level) {
            self::assertNotContains($this->path('dataforseo_costs'), $this->hrefs($this->open($level), 'Tools'), 'Kosten bei '.$level);
        }
        self::assertContains($this->path('dataforseo_costs'), $this->hrefs($this->open('admin'), 'Tools'));
    }

    public function testTheGroupOfTheCurrentPageIsHighlighted(): void
    {
        $this->login('viewer');

        $crawler = $this->client->request('GET', '/crawl-export?tenant=demo');
        self::assertCount(1, $crawler->filter('nav a.rail-item.active[title="Auswertungen"]'));
        self::assertCount(0, $crawler->filter('nav a.rail-item.active[title="Tools"]'));

        $crawler = $this->client->request('GET', '/search-console/ki?tenant=demo');
        self::assertCount(1, $crawler->filter('nav a.rail-item.active[title="KI-Analysen"]'));
        self::assertCount(0, $crawler->filter('nav a.rail-item.active[title="Tools"]'));
    }

    private function login(string $level): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], [$level]));
    }

    private function open(string $level): Crawler
    {
        $this->login($level);
        $crawler = $this->client->request('GET', '/trash?tenant=demo');
        self::assertResponseIsSuccessful();

        return $crawler;
    }

    private function path(string $route): string
    {
        return static::getContainer()->get(RouterInterface::class)->generate($route, ['tenant' => 'demo']);
    }

    /**
     * @return list<string>
     */
    private function hrefs(Crawler $crawler, string $group): array
    {
        return $crawler->filterXPath(\sprintf('//nav//a[@title="%s"]/following-sibling::ul//a', $group))->each(
            static fn (Crawler $link): string => (string) $link->attr('href'),
        );
    }
}
