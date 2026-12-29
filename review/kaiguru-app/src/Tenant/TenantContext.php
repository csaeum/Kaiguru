<?php

declare(strict_types=1);

namespace App\Tenant;

use App\Security\KaiguruUser;
use Doctrine\DBAL\ArrayParameterType;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\SecurityBundle\Security;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;

/**
 * Aktiver Mandant der Anfrage: der gewünschte aus ?tenant=, sonst der erste erlaubte.
 * Ein Mandant ohne Schema oder außerhalb der Rechte des Nutzers wird nie aktiv.
 */
final class TenantContext
{
    /** @var list<string>|null */
    private ?array $available = null;

    public function __construct(
        private readonly Security $security,
        private readonly RequestStack $requests,
        private readonly Connection $connection,
    ) {
    }

    public function active(): string
    {
        $available = $this->available();
        $requested = $this->requests->getCurrentRequest()?->query->getString('tenant');

        return \in_array($requested, $available, true) ? $requested : $available[0];
    }

    /**
     * False auf einer neuen Installation, bevor der erste Mandant angelegt ist.
     */
    public function hasTenant(): bool
    {
        return [] !== ($this->available ??= $this->loadAvailable());
    }

    /**
     * @return non-empty-list<string>
     */
    public function available(): array
    {
        $this->available ??= $this->loadAvailable();
        if ([] === $this->available) {
            throw new NotFoundHttpException('Kein Datenbestand für deine Mandanten gefunden.');
        }

        return $this->available;
    }

    /**
     * @return list<string>
     */
    private function loadAvailable(): array
    {
        $user = $this->security->getUser();
        if (!$user instanceof KaiguruUser) {
            return [];
        }

        $slugs = array_values(array_filter($user->tenants, static fn (string $slug): bool => 1 === preg_match('/^[a-z_][a-z0-9_]*$/', $slug)));
        $schemas = $this->connection->fetchFirstColumn(
            'SELECT schema_name FROM information_schema.schemata WHERE schema_name IN (?)',
            [array_map(static fn (string $slug): string => $slug.'_cf', $slugs)],
            [ArrayParameterType::STRING],
        );

        return array_values(array_filter($slugs, static fn (string $slug): bool => \in_array($slug.'_cf', $schemas, true)));
    }
}
