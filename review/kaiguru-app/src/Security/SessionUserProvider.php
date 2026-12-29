<?php

declare(strict_types=1);

namespace App\Security;

use App\Tenant\TenantRegistry;
use Symfony\Component\Security\Core\Exception\UnsupportedUserException;
use Symfony\Component\Security\Core\Exception\UserNotFoundException;
use Symfony\Component\Security\Core\User\UserInterface;
use Symfony\Component\Security\Core\User\UserProviderInterface;

/**
 * Nutzer gibt es nur in der Session, wie in cf-review. Eine neue Anmeldung läuft immer über Zitadel.
 * Bei jedem Request wird die Mandantenliste gegen die aktiven Mandanten abgeglichen: ein deaktivierter oder
 * gelöschter Mandant fällt sofort weg, bleibt keiner übrig, endet die Sitzung. Rollen aus Zitadel gelten bis
 * zum Ende der Sitzung (siehe `framework.yaml`), deshalb ist deren Laufzeit begrenzt.
 *
 * @implements UserProviderInterface<KaiguruUser>
 */
final class SessionUserProvider implements UserProviderInterface
{
    public function __construct(private readonly TenantRegistry $tenants)
    {
    }

    public function refreshUser(UserInterface $user): UserInterface
    {
        if (!$user instanceof KaiguruUser) {
            throw new UnsupportedUserException($user::class);
        }

        $active = $this->tenants->activeSlugs();
        $tenants = $user->isAdmin() ? $active : array_values(array_intersect($user->tenants, $active));
        if ([] === $tenants && !$user->isAdmin()) {
            throw new UserNotFoundException();
        }

        return $tenants === $user->tenants ? $user : $user->withTenants($tenants);
    }

    public function supportsClass(string $class): bool
    {
        return KaiguruUser::class === $class;
    }

    public function loadUserByIdentifier(string $identifier): UserInterface
    {
        throw new UserNotFoundException();
    }
}
