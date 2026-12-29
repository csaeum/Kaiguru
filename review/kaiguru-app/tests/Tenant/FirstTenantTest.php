<?php

declare(strict_types=1);

namespace App\Tests\Tenant;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use PHPUnit\Framework\Attributes\DataProvider;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Neue Installation: Es gibt noch keinen Mandanten. Der Hauptadmin muss den ersten anlegen können.
 */
final class FirstTenantTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        // Rolled back in tearDown. CASCADE also empties the rows that point to a tenant.
        $this->db->executeStatement('TRUNCATE shared.tenants CASCADE');
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    /**
     * @return iterable<string, array{string}>
     */
    public static function pages(): iterable
    {
        yield 'Startseite' => ['/'];
        yield 'Board' => ['/board'];
        yield 'Cronjob-Status' => ['/pipeline-gesundheit'];
    }

    #[DataProvider('pages')]
    public function testMainAdminIsSentToTheTenantAdministration(string $path): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Admin', null, null, [], ['admin']));

        $this->client->request('GET', $path);

        self::assertResponseRedirects('/admin/tenants');
    }

    public function testTenantAdministrationWorksWithoutAnyTenant(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Admin', null, null, [], ['admin']));

        $page = $this->client->request('GET', '/admin/tenants');

        self::assertResponseIsSuccessful();
        self::assertCount(0, $page->filter('nav.sidebar'));
    }

    public function testEveryoneElseIsLoggedOut(): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'User', null, null, ['demo'], ['main_user']));

        $this->client->request('GET', '/admin/tenants');

        self::assertContains($this->client->getResponse()->getStatusCode(), [302, 401]);
        self::assertStringNotContainsString('/admin/tenants', (string) $this->client->getResponse()->headers->get('Location'));
    }
}
