<?php

declare(strict_types=1);

namespace App\Tests\Security;

use App\Security\KaiguruUser;
use App\Security\SessionUserProvider;
use App\Tenant\TenantRegistry;
use Doctrine\DBAL\Connection;
use PHPUnit\Framework\TestCase;
use Symfony\Component\Security\Core\Exception\UserNotFoundException;

/**
 * Der Abgleich mit den aktiven Mandanten läuft bei jedem Request, ein Entzug wirkt also sofort.
 */
final class SessionUserProviderTest extends TestCase
{
    /**
     * @param list<string> $active
     */
    private function provider(array $active): SessionUserProvider
    {
        $connection = $this->createStub(Connection::class);
        $connection->method('fetchFirstColumn')->willReturn($active);

        return new SessionUserProvider(new TenantRegistry($connection));
    }

    /**
     * @param list<string> $tenants
     * @param list<string> $permissions
     */
    private function user(array $tenants, array $permissions = ['main_user']): KaiguruUser
    {
        return new KaiguruUser('1', 'Test', null, null, $tenants, $permissions);
    }

    public function testUnchangedTenantsKeepTheSameUser(): void
    {
        $user = $this->user(['a', 'b']);

        self::assertSame($user, $this->provider(['a', 'b', 'c'])->refreshUser($user));
    }

    public function testDeactivatedTenantDisappearsFromTheSession(): void
    {
        $refreshed = $this->provider(['a'])->refreshUser($this->user(['a', 'b']));

        self::assertInstanceOf(KaiguruUser::class, $refreshed);
        self::assertSame(['a'], $refreshed->tenants);
    }

    public function testUserWithoutActiveTenantIsLoggedOut(): void
    {
        $this->expectException(UserNotFoundException::class);

        $this->provider(['c'])->refreshUser($this->user(['a', 'b']));
    }

    public function testAdminStaysLoggedInWithoutAnyTenant(): void
    {
        $refreshed = $this->provider([])->refreshUser($this->user([], ['admin']));

        self::assertInstanceOf(KaiguruUser::class, $refreshed);
        self::assertSame([], $refreshed->tenants);
    }

    public function testAdminSeesNewTenantsAndLosesRemovedOnes(): void
    {
        $refreshed = $this->provider(['b', 'c'])->refreshUser($this->user(['a', 'b'], ['admin', 'main_user']));

        self::assertInstanceOf(KaiguruUser::class, $refreshed);
        self::assertSame(['b', 'c'], $refreshed->tenants);
        self::assertTrue($refreshed->isAdmin());
    }
}
