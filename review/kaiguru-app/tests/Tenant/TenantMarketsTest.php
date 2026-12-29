<?php

declare(strict_types=1);

namespace App\Tests\Tenant;

use App\Security\KaiguruUser;
use App\Tenant\TenantMarkets;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Ein Mandant kennt nur die Märkte seiner `cf_locale_map` (Issue #489): Auswahllisten und Prüfungen
 * bieten keinen fremden Markt an. Die Testmandanten leben nur in einer Transaktion.
 */
final class TenantMarketsTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->tenant('markt_eins', ['de-DE']);
        $this->tenant('markt_leer', []);
        $this->tenant('markt_fremd', ['de-DE', 'xx-XX']);
        $this->tenant('markt_fr', ['fr-FR']);
        $this->tenant('markt_dach_fr', ['de-DE', 'fr-FR']);
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    /**
     * @param list<string> $locales
     */
    private function tenant(string $slug, array $locales): void
    {
        $this->db->executeStatement('INSERT INTO shared.tenants (slug, display_name) VALUES (?, ?) ON CONFLICT DO NOTHING', [$slug, $slug]);
        $this->db->executeStatement(\sprintf('CREATE SCHEMA %s_cf', $slug));
        $this->db->executeStatement(\sprintf('CREATE TABLE %s_cf.cf_locale_map (locale text PRIMARY KEY, sw_language_id text, label text)', $slug));
        foreach ($locales as $locale) {
            $this->db->executeStatement(\sprintf('INSERT INTO %s_cf.cf_locale_map (locale) VALUES (?)', $slug), [$locale]);
        }
    }

    private function markets(): TenantMarkets
    {
        return static::getContainer()->get(TenantMarkets::class);
    }

    public function testOneMarketTenantOffersOnlyThatMarket(): void
    {
        self::assertSame(['de'], $this->markets()->channels('markt_eins'));
        self::assertSame(['de-DE'], $this->markets()->locales('markt_eins'));
    }

    public function testEmptyMapFallsBackToAllKnownMarkets(): void
    {
        self::assertSame(['de', 'at', 'ch', 'international', 'fr'], $this->markets()->channels('markt_leer'));
    }

    public function testUnknownLocaleInTheMapIsIgnored(): void
    {
        self::assertSame(['de-DE'], $this->markets()->locales('markt_fremd'));
    }

    public function testTenantWithoutSchemaGetsAllKnownMarkets(): void
    {
        self::assertSame(['de-DE', 'de-AT', 'de-CH', 'en-INT', 'fr-FR'], $this->markets()->locales('gibt_es_nicht'));
    }

    public function testFrenchTenantOffersOnlyFrance(): void
    {
        self::assertSame(['fr'], $this->markets()->channels('markt_fr'));
        self::assertSame(['fr-FR' => 'fr'], $this->markets()->map('markt_fr'));
    }

    public function testTenantWithGermanAndFrenchKeepsBoth(): void
    {
        self::assertSame(['de', 'fr'], $this->markets()->channels('markt_dach_fr'));
    }

    public function testFrenchTenantRejectsGermanMarketsAndAcceptsFrance(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['markt_fr'], ['main_admin']));

        foreach (['de', 'at', 'ch', 'international'] as $channel) {
            $this->client->request('GET', '/matomo?tenant=markt_fr&sales_channel='.$channel);
            self::assertResponseStatusCodeSame(400, 'Markt '.$channel);
        }

        $this->client->request('GET', '/matomo?tenant=markt_fr&sales_channel=fr');
        self::assertNotSame(400, $this->client->getResponse()->getStatusCode());
    }

    public function testDefaultMarketIsTheFirstMarketOfTheTenant(): void
    {
        self::assertSame('de', $this->markets()->defaultChannel('markt_eins'));
        self::assertSame('fr', $this->markets()->defaultChannel('markt_fr'));

        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['markt_fr'], ['main_admin']));
        // No sales_channel given: the page must not insist on the German market.
        $this->client->request('GET', '/matomo?tenant=markt_fr');
        self::assertNotSame(400, $this->client->getResponse()->getStatusCode());
    }

    public function testPageRejectsAMarketTheTenantDoesNotHave(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['markt_eins'], ['main_admin']));

        foreach (['at', 'ch', 'international'] as $channel) {
            $this->client->request('GET', '/matomo?tenant=markt_eins&sales_channel='.$channel);
            self::assertResponseStatusCodeSame(400, 'Markt '.$channel);
        }
    }

    public function testPageStillAcceptsAMarketOfTheTenant(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['markt_leer'], ['main_admin']));

        // Without data tables the page may fail, but it must get past the market check.
        $this->client->request('GET', '/matomo?tenant=markt_leer&sales_channel=at');
        self::assertNotSame(400, $this->client->getResponse()->getStatusCode());
    }
}
