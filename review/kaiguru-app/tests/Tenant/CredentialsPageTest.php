<?php

declare(strict_types=1);

namespace App\Tests\Tenant;

use App\Security\KaiguruUser;
use App\Tenant\CredentialServices;
use App\Tenant\CredentialStore;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Zugangsdaten-Seite gegen das echte Schema: feldweises Speichern, leere Felder, Maskierung, Google-Block.
 */
final class CredentialsPageTest extends WebTestCase
{
    private const URL = '/admin/tenants/demo/credentials';

    private KernelBrowser $client;
    private Connection $db;
    private CredentialStore $store;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->store = static::getContainer()->get(CredentialStore::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->db->executeStatement("DELETE FROM shared.tenant_credentials WHERE tenant_slug = 'demo' AND service IN ('bing_webmaster', 'gsc', 'google_ads', 'dataforseo')");
        $this->login(['admin']);
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    /**
     * @param list<string> $roles
     */
    private function login(array $roles): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], $roles));
    }

    private function token(string $tab = 'bing'): string
    {
        return (string) $this->client->request('GET', self::URL.'?tab='.$tab)->filter('input[name=_token]')->attr('value');
    }

    private function save(string $service, string $field, string $value, string $tab = 'bing'): void
    {
        $this->client->request('POST', \sprintf('/admin/tenants/demo/credentials/%s/field/%s', $service, $field), ['_token' => $this->token($tab), 'value' => $value]);
    }

    public function testMainUserIsDenied(): void
    {
        $this->login(['main_user']);
        $this->client->request('GET', self::URL);

        self::assertResponseStatusCodeSame(403);
    }

    public function testUnknownTenantIs404(): void
    {
        $this->client->request('GET', '/admin/tenants/gibtesnicht/credentials');

        self::assertResponseStatusCodeSame(404);
    }

    public function testSavingOneFieldKeepsTheOthers(): void
    {
        $this->save('bing_webmaster', 'api_key', 'abcdef1234567890');  // gitleaks:allow - made-up value
        $this->save('bing_webmaster', 'sites', '{"de": "https://example.de/"}');

        self::assertSame(['api_key' => 'abcdef1234567890', 'sites' => ['de' => 'https://example.de/']], $this->store->get('demo', 'bing_webmaster'));  // gitleaks:allow - made-up value
        self::assertArrayHasKey('api_key', $this->store->fieldTimestamps('demo', 'bing_webmaster'));
        self::assertArrayHasKey('sites', $this->store->fieldTimestamps('demo', 'bing_webmaster'));
    }

    public function testMatomoUrlIsATenantFieldAndExamplesCanBeCopied(): void
    {
        $page = $this->client->request('GET', self::URL.'?tab=matomo');

        self::assertCount(1, $page->filter('#f-matomo-api_url'));
        // The examples stay visible next to their copy button, "..." fields get neither.
        self::assertSame(
            ['https://matomo.example.com/index.php'],
            [$page->filter('[data-controller="clipboard"] code')->first()->text()],
        );
        self::assertCount(2, $page->filter('[data-action="clipboard#copy"]'));
    }

    public function testUnknownMarketCodesAreRejected(): void
    {
        $this->save('bing_webmaster', 'sites', '{"en": "https://example.com/"}');

        self::assertNull($this->store->get('demo', 'bing_webmaster'));
        $this->client->followRedirect();
        self::assertSelectorTextContains('body', 'unbekannte Marktcodes (en)');
    }

    public function testMarketCodesOfDomainMarketsAreTheValues(): void
    {
        self::assertSame(['de', 'international.'], CredentialServices::marketCodes('domain_markets', ['example.de' => 'de', 'example.com' => 'international.']));
        self::assertSame([], CredentialServices::marketCodes('token_auth', ['x' => 'y']));
    }

    public function testEmptyValueChangesNothing(): void
    {
        $this->save('bing_webmaster', 'api_key', 'abcdef1234567890');  // gitleaks:allow - made-up value
        $this->save('bing_webmaster', 'api_key', '   ');

        self::assertSame('abcdef1234567890', ($this->store->get('demo', 'bing_webmaster') ?? [])['api_key'] ?? null);
    }

    public function testSecretIsNeverShownInFull(): void
    {
        $this->save('bing_webmaster', 'api_key', 'abcdef1234567890');  // gitleaks:allow - made-up value
        $html = $this->client->request('GET', self::URL.'?tab=bing')->html();

        self::assertStringNotContainsString('abcdef1234567890', $html);
        self::assertStringContainsString('abcde...67890', $html);
    }

    public function testStoredValueIsEncrypted(): void
    {
        $this->save('dataforseo', 'login', 'meine-kennung', 'dataforseo');
        $raw = $this->db->fetchOne("SELECT encrypted_value FROM shared.tenant_credentials WHERE tenant_slug = 'demo' AND service = 'dataforseo'");
        $raw = \is_resource($raw) ? (string) stream_get_contents($raw) : (string) $raw;

        self::assertStringNotContainsString('meine-kennung', $raw);
    }

    public function testJsonFieldMustBeAnObject(): void
    {
        $this->save('bing_webmaster', 'sites', '["a"]');
        $this->save('bing_webmaster', 'sites', 'kein json');

        self::assertNull($this->store->get('demo', 'bing_webmaster'));
    }

    public function testWrongTokenIsRejected(): void
    {
        $this->client->request('POST', '/admin/tenants/demo/credentials/bing_webmaster/field/api_key', ['_token' => 'falsch', 'value' => 'x']);

        self::assertResponseStatusCodeSame(403);
        self::assertNull($this->store->get('demo', 'bing_webmaster'));
    }

    public function testUnknownServiceAndFieldAre404(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/admin/tenants/demo/credentials/unsinn/field/api_key', ['_token' => $token, 'value' => 'x']);
        self::assertResponseStatusCodeSame(404);
        $this->client->request('POST', '/admin/tenants/demo/credentials/bing_webmaster/field/unsinn', ['_token' => $token, 'value' => 'x']);
        self::assertResponseStatusCodeSame(404);
    }

    public function testGoogleSharedClientWritesBothButNeverTheRefreshToken(): void
    {
        $this->store->setField('demo', 'gsc', 'refresh_token', 'gsc-refresh-token-aaa');
        $this->store->setField('demo', 'google_ads', 'refresh_token', 'ads-refresh-token-bbb');

        $this->client->request('POST', '/admin/tenants/demo/credentials/google/shared-client', ['_token' => $this->token('google'), 'client_id' => 'client-id-12345', 'client_secret' => '']);

        self::assertSame('client-id-12345', ($this->store->get('demo', 'gsc') ?? [])['client_id'] ?? null);
        self::assertSame('client-id-12345', ($this->store->get('demo', 'google_ads') ?? [])['client_id'] ?? null);
        self::assertSame('gsc-refresh-token-aaa', ($this->store->get('demo', 'gsc') ?? [])['refresh_token'] ?? null);
        self::assertSame('ads-refresh-token-bbb', ($this->store->get('demo', 'google_ads') ?? [])['refresh_token'] ?? null);
        self::assertArrayNotHasKey('client_secret', $this->store->get('demo', 'gsc') ?? []);
    }

    public function testLanguageSyncWithoutAgentShowsAHint(): void
    {
        $this->client->request('POST', '/admin/tenants/demo/languages/sync', ['_token' => $this->token()]);
        $this->client->followRedirect();

        self::assertSelectorTextContains('main', 'Sprach-Abgleich nicht möglich');
    }

    public function testTenantListLinksToCredentials(): void
    {
        $this->client->request('GET', '/admin/tenants');

        self::assertResponseIsSuccessful();
        self::assertSelectorExists('a[href*="/admin/tenants/demo/credentials"]');
    }
}
