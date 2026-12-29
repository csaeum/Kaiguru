<?php

declare(strict_types=1);

namespace App\Security;

/**
 * Leitet aus den Zitadel-Rollen Mandanten und Rechtestufe ab. Eine Regel, keine Ausnahme:
 * "rolle_…" ist eine Stufe, "tenant_<slug>" ist die Mitgliedschaft in einem Mandanten, jede
 * andere Rolle wird ignoriert. Alte Namen ohne Präfix gelten bewusst nicht mehr.
 */
final class SessionUserFactory
{
    private const CLAIM_ROLES = 'urn:zitadel:iam:org:project:roles';
    private const CLAIM_ORGANISATION = 'urn:zitadel:iam:user:resourceowner:name';
    private const TENANT_PREFIX = 'tenant_';

    /**
     * Zitadel-Rolle => interne Stufe, von der höchsten zur niedrigsten. Die internen Namen sind
     * die Grundlage der Symfony-Rollen (ROLE_ADMIN, ROLE_PROJECT_ADMIN, ROLE_MAIN_USER, ROLE_VIEWER).
     */
    private const LEVELS = [
        'rolle_main_admin' => 'admin',
        'rolle_project_admin' => 'project_admin',
        'rolle_main_user' => 'main_user',
        'rolle_viewer' => 'viewer',
    ];

    /**
     * @param array<array-key, mixed> $claims
     * @param list<string>            $knownTenants aktive Mandanten aus shared.tenants
     *
     * @throws LoginDeniedException wenn Rechtestufe oder Mandant fehlt
     */
    public function create(array $claims, array $knownTenants): KaiguruUser
    {
        $subject = self::text($claims['sub'] ?? null);
        if (null === $subject) {
            throw new LoginDeniedException('Zitadel hat keine Nutzerkennung geliefert.');
        }

        $roles = $claims[self::CLAIM_ROLES] ?? [];
        $roles = \is_array($roles) ? array_map(strval(...), array_keys($roles)) : [];

        $permissions = array_values(array_intersect_key(self::LEVELS, array_flip($roles)));
        if ([] === $permissions) {
            throw new LoginDeniedException('Keine Stufen-Rolle im Token (rolle_main_admin, rolle_project_admin, rolle_main_user oder rolle_viewer). Die Rolle im Projekt fehlt für diesen Nutzer.');
        }

        $tenants = array_intersect(self::tenantSlugs($roles), $knownTenants);
        if (\in_array('admin', $permissions, true)) {
            $tenants = $knownTenants;
        }
        // The main admin gets in without any tenant, otherwise nobody could create the first one.
        if ([] === $tenants && !\in_array('admin', $permissions, true)) {
            throw new LoginDeniedException('Keinem Mandanten zugeordnet. Mindestens eine Rolle tenant_<mandant> zuweisen.');
        }
        $tenants = array_values(array_unique($tenants));
        sort($tenants);

        $email = self::text($claims['email'] ?? null);

        return new KaiguruUser(
            $subject,
            self::text($claims['name'] ?? null) ?? self::text($claims['preferred_username'] ?? null) ?? $email ?? $subject,
            $email,
            self::text($claims[self::CLAIM_ORGANISATION] ?? null),
            $tenants,
            $permissions,
        );
    }

    /**
     * Slugs aus den Rollen mit dem Präfix tenant_, alle anderen Rollen bleiben außen vor.
     *
     * @param list<string> $roles
     *
     * @return list<string>
     */
    private static function tenantSlugs(array $roles): array
    {
        $slugs = [];
        foreach ($roles as $role) {
            $role = strtolower(trim($role));
            if (!str_starts_with($role, self::TENANT_PREFIX)) {
                continue;
            }
            $slug = (string) preg_replace('/[^a-z0-9_]/', '', substr($role, \strlen(self::TENANT_PREFIX)));
            if ('' !== $slug) {
                $slugs[] = $slug;
            }
        }

        return $slugs;
    }

    /**
     * @return non-empty-string|null
     */
    private static function text(mixed $value): ?string
    {
        return \is_string($value) && '' !== $value ? $value : null;
    }
}
