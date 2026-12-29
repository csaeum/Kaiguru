<?php

declare(strict_types=1);

namespace App\Tests\Security;

use Doctrine\DBAL\Connection;
use Doctrine\DBAL\DriverManager;
use Symfony\Bundle\FrameworkBundle\Test\KernelTestCase;

/**
 * Die App läuft in Produktion als Rolle cf_review, in DDEV und CI als Superuser. Dort fällt ein fehlendes
 * Leserecht nie auf. Dieser Test prüft deshalb direkt die Rechte: Jede Tabelle und jede View der
 * DWH-Schemas (Mandanten, Vorlage) muss für cf_review lesbar sein (Issue #505, Migration z22). Eine neue
 * Tabelle ohne dieses Recht macht ihn rot.
 */
final class DwhReadPrivilegeTest extends KernelTestCase
{
    private Connection $db;

    protected function setUp(): void
    {
        self::bootKernel();
        $this->db = static::getContainer()->get(Connection::class);

        if (!$this->db->fetchOne("SELECT 1 FROM pg_roles WHERE rolname = 'cf_review'")) {
            self::markTestSkipped('Die Rolle cf_review existiert in dieser Datenbank nicht.');
        }
        if (!$this->db->fetchOne("SELECT to_regprocedure('shared.migration_targets()') IS NOT NULL")) {
            self::markTestSkipped('shared.migration_targets() fehlt (Migration z18 nicht eingespielt).');
        }
    }

    public function testCfReviewHasSelectOnEveryDwhObject(): void
    {
        $missing = $this->db->fetchFirstColumn(
            "SELECT n.nspname || '.' || c.relname
               FROM shared.migration_targets() t
               JOIN pg_namespace n ON n.nspname = t.dwh_schema
               JOIN pg_class c ON c.relnamespace = n.oid AND c.relkind IN ('r', 'v', 'm', 'p')
              WHERE NOT has_table_privilege('cf_review', c.oid, 'SELECT')
              ORDER BY 1",
        );

        self::assertSame([], $missing, "cf_review hat kein SELECT auf:\n".implode("\n", $missing));
    }

    /**
     * Gegenprobe mit echter Verbindung als cf_review: Die Prüfung der Rechte oben muss dasselbe
     * ergeben wie ein tatsächlicher Zugriff.
     */
    public function testCfReviewCanReadEveryDwhObjectWithARealConnection(): void
    {
        try {
            $app = DriverManager::getConnection([...$this->db->getParams(), 'user' => 'cf_review', 'password' => 'local_only']);
            $app->executeQuery('SELECT 1');
        } catch (\Throwable) {
            self::markTestSkipped('Kein Login als cf_review mit dem lokalen Passwort möglich.');
        }

        $objects = $this->db->fetchFirstColumn(
            "SELECT quote_ident(n.nspname) || '.' || quote_ident(c.relname)
               FROM shared.migration_targets() t
               JOIN pg_namespace n ON n.nspname = t.dwh_schema
               JOIN pg_class c ON c.relnamespace = n.oid AND c.relkind IN ('r', 'v', 'm', 'p')
              ORDER BY 1",
        );

        $denied = [];
        foreach ($objects as $object) {
            try {
                // Privileges are checked when the statement is planned, no row is needed.
                $app->executeQuery("SELECT 1 FROM $object LIMIT 0");
            } catch (\Throwable) {
                $denied[] = $object;
            }
        }

        self::assertSame([], $denied, "cf_review darf nicht lesen:\n".implode("\n", $denied));
    }
}
