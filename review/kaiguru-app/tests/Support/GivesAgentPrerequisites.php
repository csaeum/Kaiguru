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

namespace App\Tests\Support;

use Doctrine\DBAL\Connection;

/**
 * Legt an, was TaskPrerequisites verlangt: ohne Sitecrawl und Schreibzugang startet kein Agent.
 */
trait GivesAgentPrerequisites
{
    private function givePrerequisites(Connection $db, string $tenant = 'demo'): void
    {
        foreach (['de', 'at', 'ch', 'international'] as $channel) {
            $db->executeStatement(
                "INSERT INTO {$tenant}.site_crawl_runs (sales_channel, last_attempt_at, last_success_at, last_status) VALUES (?, now(), now(), 'ok')
                 ON CONFLICT (sales_channel) DO UPDATE SET last_success_at = now()",
                [$channel],
            );
        }
        $db->executeStatement(
            "INSERT INTO shared.tenant_credentials (tenant_slug, service, encrypted_value) VALUES (?, 'shopware_write', 'x') ON CONFLICT DO NOTHING",
            [$tenant],
        );
    }
}
