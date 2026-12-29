<?php

declare(strict_types=1);

namespace App\Security;

use Symfony\Component\Security\Core\User\UserInterface;

/**
 * Angemeldeter Nutzer. Lebt nur in der Session, Quelle der Rechte sind die Zitadel-Rollen beim Login.
 */
final class KaiguruUser implements UserInterface
{
    /**
     * @param non-empty-string $subject
     * @param list<string>     $tenants
     * @param list<string>     $permissions
     */
    public function __construct(
        private readonly string $subject,
        public readonly string $name,
        public readonly ?string $email,
        public readonly ?string $organisation,
        public readonly array $tenants,
        private readonly array $permissions,
    ) {
    }

    public function getUserIdentifier(): string
    {
        return $this->subject;
    }

    #[\Deprecated]
    public function eraseCredentials(): void
    {
    }

    /**
     * Derselbe Nutzer mit einer neuen Mandantenliste, etwa nach der Prüfung gegen die Registry.
     *
     * @param list<string> $tenants
     */
    public function withTenants(array $tenants): self
    {
        return new self($this->subject, $this->name, $this->email, $this->organisation, $tenants, $this->permissions);
    }

    public function isAdmin(): bool
    {
        return \in_array('admin', $this->permissions, true);
    }

    /**
     * @return list<string>
     */
    public function getRoles(): array
    {
        return ['ROLE_USER', ...array_map(
            static fn (string $permission): string => 'ROLE_'.strtoupper($permission),
            $this->permissions,
        )];
    }
}
