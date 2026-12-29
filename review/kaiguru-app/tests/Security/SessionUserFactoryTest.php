<?php

declare(strict_types=1);

namespace App\Tests\Security;

use App\Security\LoginDeniedException;
use App\Security\SessionUserFactory;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class SessionUserFactoryTest extends TestCase
{
    private const ROLES = 'urn:zitadel:iam:org:project:roles';

    public function testMainUserSeesOnlyAssignedKnownTenants(): void
    {
        $user = (new SessionUserFactory())->create([
            'sub' => '1',
            'name' => 'Test',
            self::ROLES => ['rolle_main_user' => [], 'tenant_Demo' => [], 'tenant_unbekannt' => []],
        ], ['andere', 'demo']);

        self::assertSame(['demo'], $user->tenants);
        self::assertFalse($user->isAdmin());
        self::assertSame(['ROLE_USER', 'ROLE_MAIN_USER'], $user->getRoles());
    }

    public function testMainAdminSeesAllTenantsWithoutAnyTenantRole(): void
    {
        $user = (new SessionUserFactory())->create(['sub' => '1', self::ROLES => ['rolle_main_admin' => []]], ['b', 'a']);

        self::assertSame(['a', 'b'], $user->tenants);
        self::assertTrue($user->isAdmin());
        self::assertSame(['ROLE_USER', 'ROLE_ADMIN'], $user->getRoles());
    }

    public function testMainAdminGetsInOnANewInstallationWithoutTenants(): void
    {
        $user = (new SessionUserFactory())->create(['sub' => '1', self::ROLES => ['rolle_main_admin' => []]], []);

        self::assertSame([], $user->tenants);
        self::assertTrue($user->isAdmin());
    }

    /**
     * @return iterable<string, array{string, string}>
     */
    public static function levels(): iterable
    {
        yield 'Projekt-Admin' => ['rolle_project_admin', 'ROLE_PROJECT_ADMIN'];
        yield 'User' => ['rolle_main_user', 'ROLE_MAIN_USER'];
        yield 'Nur-Lesen' => ['rolle_viewer', 'ROLE_VIEWER'];
    }

    #[DataProvider('levels')]
    public function testEachLevelMapsToItsSymfonyRoleAndKeepsOnlyOwnTenants(string $zitadelRole, string $symfonyRole): void
    {
        $user = (new SessionUserFactory())->create([
            'sub' => '1',
            self::ROLES => [$zitadelRole => [], 'tenant_demo' => []],
        ], ['andere', 'demo']);

        self::assertSame(['demo'], $user->tenants);
        self::assertFalse($user->isAdmin());
        self::assertSame(['ROLE_USER', $symfonyRole], $user->getRoles());
    }

    public function testSeveralLevelsAreAllKeptSoTheHierarchyPicksTheHighest(): void
    {
        $user = (new SessionUserFactory())->create([
            'sub' => '1',
            self::ROLES => ['rolle_viewer' => [], 'rolle_project_admin' => [], 'tenant_demo' => []],
        ], ['demo']);

        self::assertSame(['ROLE_USER', 'ROLE_PROJECT_ADMIN', 'ROLE_VIEWER'], $user->getRoles());
    }

    public function testNameFallsBackToUsernameThenEmail(): void
    {
        $factory = new SessionUserFactory();
        $roles = [self::ROLES => ['rolle_main_admin' => []]];

        self::assertSame('u', $factory->create(['sub' => '1', 'preferred_username' => 'u', 'email' => 'e'] + $roles, ['a'])->name);
        self::assertSame('e', $factory->create(['sub' => '1', 'email' => 'e'] + $roles, ['a'])->name);
    }

    public function testMissingLevelIsDenied(): void
    {
        $this->expectException(LoginDeniedException::class);
        $this->expectExceptionMessage('rolle_main_admin');

        (new SessionUserFactory())->create(['sub' => '1', self::ROLES => ['tenant_demo' => []]], ['demo']);
    }

    /**
     * @return iterable<string, array{string}>
     */
    public static function oldRoleNames(): iterable
    {
        yield 'admin' => ['admin'];
        yield 'reviewer' => ['reviewer'];
        yield 'viewer ohne Präfix' => ['viewer'];
        yield 'tenant_admin' => ['tenant_admin'];
    }

    #[DataProvider('oldRoleNames')]
    public function testOldRoleNamesGrantNothing(string $role): void
    {
        $this->expectException(LoginDeniedException::class);

        (new SessionUserFactory())->create(['sub' => '1', self::ROLES => [$role => [], 'tenant_demo' => []]], ['demo']);
    }

    public function testTenantRoleWithoutPrefixIsNoTenant(): void
    {
        $this->expectException(LoginDeniedException::class);
        $this->expectExceptionMessage('tenant_<mandant>');

        (new SessionUserFactory())->create(['sub' => '1', self::ROLES => ['rolle_main_user' => [], 'demo' => []]], ['demo']);
    }

    public function testLevelWithoutKnownTenantIsDenied(): void
    {
        $this->expectException(LoginDeniedException::class);

        (new SessionUserFactory())->create(['sub' => '1', self::ROLES => ['rolle_main_user' => [], 'tenant_weg' => []]], ['demo']);
    }

    public function testLevelRoleIsNeverReadAsTenant(): void
    {
        // A tenant called "viewer" would need the role tenant_viewer, rolle_viewer can never be one.
        $this->expectException(LoginDeniedException::class);

        (new SessionUserFactory())->create(['sub' => '1', self::ROLES => ['rolle_main_user' => []]], ['rolle_main_user', 'viewer']);
    }

    public function testMissingRolesAreDenied(): void
    {
        $this->expectException(LoginDeniedException::class);

        (new SessionUserFactory())->create(['sub' => '1'], ['demo']);
    }
}
