<?php

/*
 * This file is part of Kaiguru.
 *
 * (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
 *
 * This source file is subject to the GNU Affero General Public License v3
 * that is bundled with this source code in the file LICENSE.
 */

declare(strict_types=1);

namespace App\Task;

use App\Tenant\CredentialStore;
use App\Tenant\Market;
use App\Tenant\Schema;
use Doctrine\DBAL\Connection;

/**
 * Was vorhanden sein muss, bevor die Agenten an einer Aufgabe arbeiten dürfen: ohne Sitecrawl lässt sich
 * kein interner Link prüfen, ohne Schreibzugang endet eine Shopware-Aufgabe erst bei der Veröffentlichung.
 */
final readonly class TaskPrerequisites
{
    public const SHOP_ACCESS = 'Der Shopware-Schreibzugang ist nicht hinterlegt (Zugangsdaten des Mandanten).';

    public function __construct(
        private Connection $connection,
        private CredentialStore $credentials,
    ) {
    }

    /**
     * @param array<string, mixed> $task
     *
     * @return list<string> leer, wenn alles vorhanden ist
     */
    public function missing(string $tenant, array $task): array
    {
        $missing = [];
        $channel = Market::CHANNELS[(string) ($task['locale'] ?? '')] ?? null;
        $crawled = null !== $channel && false !== $this->connection->fetchOne(
            \sprintf('SELECT 1 FROM %s.site_crawl_runs WHERE sales_channel = ? AND last_success_at IS NOT NULL', Schema::dwh($tenant)),
            [$channel],
        );
        if (!$crawled) {
            $missing[] = \sprintf('Für den Markt „%s“ gibt es noch keinen erfolgreichen Sitecrawl.', $channel ?? '?');
        }
        if (str_starts_with((string) ($task['cms_type'] ?? ''), 'shopware_') && !$this->hasShopAccess($tenant)) {
            $missing[] = self::SHOP_ACCESS;
        }

        return $missing;
    }

    public function hasShopAccess(string $tenant): bool
    {
        return isset($this->credentials->configuredServices($tenant)['shopware_write']);
    }
}
