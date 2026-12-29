<?php

declare(strict_types=1);

namespace App\Tests\Tenant;

use App\Security\KaiguruUser;
use App\Tenant\CredentialStore;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Ein Projekt-Admin pflegt nur die Zugangsdaten seiner eigenen Mandanten (Issue #507). Ohne diese
 * Prüfung hätte jede URL mit einem fremden Mandantennamen funktioniert, die Stufe allein genügte.
 */
final class CredentialsAccessTest extends WebTestCase
{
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
        foreach (['demo' => 'P', 'fremder_mandant' => 'F'] as $slug => $name) {
            $this->db->executeStatement('INSERT INTO shared.tenants (slug, display_name) VALUES (?, ?) ON CONFLICT DO NOTHING', [$slug, $name]);
        }
        $this->db->executeStatement("DELETE FROM shared.tenant_credentials WHERE tenant_slug IN ('demo', 'fremder_mandant') AND service = 'bing_webmaster'");
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    /**
     * @param list<string> $tenants
     */
    private function login(string $level, array $tenants): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, $tenants, [$level]));
    }

    private function token(): string
    {
        return (string) $this->client->request('GET', '/admin/tenants/demo/credentials?tab=bing')->filter('input[name=_token]')->attr('value');
    }

    public function testProjectAdminOpensOwnTenantButNotAForeignOne(): void
    {
        $this->login('project_admin', ['demo']);

        $this->client->request('GET', '/admin/tenants/demo/credentials');
        self::assertResponseIsSuccessful();

        // 404 statt 403: der Name eines fremden Mandanten wird nicht bestätigt.
        $this->client->request('GET', '/admin/tenants/fremder_mandant/credentials');
        self::assertResponseStatusCodeSame(404);
    }

    public function testTheOtherDirectionIsClosedToo(): void
    {
        $this->login('project_admin', ['fremder_mandant']);

        $this->client->request('GET', '/admin/tenants/demo/credentials');
        self::assertResponseStatusCodeSame(404);
    }

    public function testForeignTenantCanNotBeWrittenEvenWithAValidToken(): void
    {
        $this->login('project_admin', ['demo']);
        $token = $this->token();

        $this->client->request('POST', '/admin/tenants/fremder_mandant/credentials/bing_webmaster/field/api_key', ['_token' => $token, 'value' => 'geheim-wert']);
        self::assertResponseStatusCodeSame(404);
        $this->client->request('POST', '/admin/tenants/fremder_mandant/credentials/google/shared-client', ['_token' => $token, 'client_id' => 'x']);
        self::assertResponseStatusCodeSame(404);
        $this->client->request('POST', '/admin/tenants/fremder_mandant/languages/sync', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);

        self::assertArrayNotHasKey('bing_webmaster', $this->store->configuredServices('fremder_mandant'));
    }

    public function testOwnTenantCanBeWritten(): void
    {
        $this->login('project_admin', ['demo']);

        $this->client->request('POST', '/admin/tenants/demo/credentials/bing_webmaster/field/api_key', ['_token' => $this->token(), 'value' => 'mein-wert']);

        self::assertArrayHasKey('bing_webmaster', $this->store->configuredServices('demo'));
    }

    public function testProjectAdminSeesOnlyOwnTenantsAndNoCreateForm(): void
    {
        $this->login('project_admin', ['demo']);

        $this->client->request('GET', '/admin/tenants');
        self::assertResponseIsSuccessful();
        self::assertSelectorExists('a[href*="/admin/tenants/demo/credentials"]');
        self::assertSelectorNotExists('a[href*="/admin/tenants/fremder_mandant/credentials"]');
        self::assertStringNotContainsString('Neuen Mandanten anlegen', (string) $this->client->getResponse()->getContent());
        self::assertSelectorNotExists('form[action*="/admin/tenants/new"]');
    }

    public function testMainAdminSeesEveryTenantAndTheCreateSection(): void
    {
        $this->login('admin', ['demo']);

        $this->client->request('GET', '/admin/tenants');
        self::assertResponseIsSuccessful();
        self::assertSelectorExists('a[href*="/admin/tenants/demo/credentials"]');
        self::assertSelectorExists('a[href*="/admin/tenants/fremder_mandant/credentials"]');
        self::assertStringContainsString('Neuen Mandanten anlegen', (string) $this->client->getResponse()->getContent());

        $this->client->request('GET', '/admin/tenants/fremder_mandant/credentials');
        self::assertResponseIsSuccessful();
    }

    public function testProjectAdminCanNotCreateATenant(): void
    {
        $this->login('project_admin', ['demo']);
        $token = $this->token();

        $this->client->request('POST', '/admin/tenants/new', ['_token' => $token, 'slug' => 'neuer_mandant', 'display_name' => 'Neu', 'markets' => ['de-DE']]);

        self::assertResponseStatusCodeSame(403);
        self::assertSame(0, (int) $this->db->fetchOne("SELECT count(*) FROM shared.tenants WHERE slug = 'neuer_mandant'"));
    }
}
