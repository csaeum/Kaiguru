<?php

declare(strict_types=1);

namespace App\Tests\Tenant;

use App\Security\KaiguruUser;
use App\Tenant\TenantProvisioner;
use App\Tenant\TenantProvisionException;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\DriverManager;
use PHPUnit\Framework\Attributes\DataProvider;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Mandanten anlegen gegen das echte Schema (Issue #321). Die Vorlage baut das Betreiber-Skript
 * deploy/build-tenant-template.sh, das Klonen läuft mit echtem pg_dump und psql. Was die Tests an
 * Schemas anlegen, wird danach wieder entfernt.
 */
final class TenantOnboardingTest extends WebTestCase
{
    private const SLUG = 'zz_onboard_test';
    private const SLUG_APP_ROLE = 'zz_onboard_role';

    /** Tabellen mit Startdaten, die jeder Mandant vollständig bekommt. */
    private const SEED_TABLES = ['prompt_texts', 'field_blocklist', 'cf_crawl_selectors', 'field_templates'];

    private static bool $templateBuiltByTest = false;

    /** @var array<string, string> */
    private static array $environment = [];

    private KernelBrowser $client;
    private Connection $db;

    public static function tearDownAfterClass(): void
    {
        if (self::$templateBuiltByTest) {
            self::psql('DROP SCHEMA IF EXISTS tenant_template_cf CASCADE; DROP SCHEMA IF EXISTS tenant_template CASCADE;');
            self::$templateBuiltByTest = false;
        }
        parent::tearDownAfterClass();
    }

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->dropSchemas();
        self::$environment = self::environment($this->db);
        $this->ensureTemplate();
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->client->loginUser(new KaiguruUser('1', 'Admin', 'admin@example.test', null, ['demo'], ['admin']));
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        $this->dropSchemas();
        parent::tearDown();
    }

    /**
     * @return array<string, string>
     */
    private static function environment(Connection $connection): array
    {
        $params = $connection->getParams();

        return [
            'PGHOST' => (string) ($params['host'] ?? 'localhost'),
            'PGPORT' => (string) ($params['port'] ?? 5432),
            'PGUSER' => (string) ($params['user'] ?? ''),
            'PGPASSWORD' => (string) ($params['password'] ?? ''),
            'PGDATABASE' => (string) ($params['dbname'] ?? ''),
            'PATH' => getenv('PATH') ?: '/usr/local/bin:/usr/bin:/bin',
        ];
    }

    /**
     * @param list<string>          $command
     * @param array<string, string> $environment
     */
    private static function execute(array $command, array $environment, ?string $input = null): void
    {
        $process = proc_open($command, [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes, null, $environment);
        self::assertIsResource($process);
        fwrite($pipes[0], $input ?? '');
        fclose($pipes[0]);
        $output = stream_get_contents($pipes[1]).stream_get_contents($pipes[2]);
        fclose($pipes[1]);
        fclose($pipes[2]);

        self::assertSame(0, proc_close($process), $command[0].' fehlgeschlagen: '.$output);
    }

    private static function psql(string $sql): void
    {
        self::execute(['psql', '-v', 'ON_ERROR_STOP=1', '-qAt', '-c', $sql], self::$environment);
    }

    private function templateScript(): string
    {
        foreach ([\dirname(__DIR__, 4).'/deploy/build-tenant-template.sh', '/kaiguru-deploy/build-tenant-template.sh'] as $path) {
            if (is_file($path)) {
                return $path;
            }
        }
        self::markTestSkipped('deploy/build-tenant-template.sh ist hier nicht erreichbar.');
    }

    private function ensureTemplate(): void
    {
        if ([] !== $this->db->fetchFirstColumn("SELECT 1 FROM information_schema.schemata WHERE schema_name = 'tenant_template'")) {
            return;
        }
        $script = file_get_contents($this->templateScript());
        self::assertNotFalse($script);
        self::execute(['bash', '-s'], self::environment($this->db), $script);
        self::$templateBuiltByTest = true;
    }

    private function dropSchemas(): void
    {
        foreach ([self::SLUG, self::SLUG_APP_ROLE] as $slug) {
            $this->db->executeStatement('DROP SCHEMA IF EXISTS '.$slug.'_cf CASCADE');
            $this->db->executeStatement('DROP SCHEMA IF EXISTS '.$slug.' CASCADE');
        }
    }

    private function token(): string
    {
        return (string) $this->client->request('GET', '/admin/tenants')->filter('input[name=_token]')->attr('value');
    }

    /**
     * @param list<string> $locales
     */
    private function create(string $slug, array $locales, string $name = 'Test Mandant', ?string $token = null): void
    {
        $this->client->request('POST', '/admin/tenants/new', ['_token' => $token ?? $this->token(), 'slug' => $slug, 'display_name' => $name, 'locales' => $locales]);
    }

    private function tenantExists(string $slug): bool
    {
        return false !== $this->db->fetchOne('SELECT 1 FROM shared.tenants WHERE slug = ?', [$slug]);
    }

    /**
     * @return list<string>
     */
    private function tables(string $schema): array
    {
        return $this->db->fetchFirstColumn("SELECT table_name FROM information_schema.tables WHERE table_schema = ? AND table_type = 'BASE TABLE' ORDER BY 1", [$schema]);
    }

    /**
     * Fingerabdruck eines Schemas aus dem Katalog: Spalten, Constraints, Indizes, Trigger, Funktionen
     * und optional die Tabellenrechte. Der Schemaname wird durch einen Platzhalter ersetzt, damit
     * Vorlage und Klon vergleichbar sind.
     *
     * @return list<string>
     */
    private function signature(string $schema, bool $withGrants): array
    {
        $queries = [
            "SELECT 'column ' || c.relname || '.' || a.attname || ' ' || format_type(a.atttypid, a.atttypmod) || ' notnull=' || a.attnotnull::text || ' default=' || coalesce(pg_get_expr(d.adbin, d.adrelid), '')
             FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
             WHERE c.relnamespace = ?::regnamespace AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped",
            "SELECT 'constraint ' || conrelid::regclass::text || ' ' || conname || ' ' || pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace = ?::regnamespace",
            "SELECT 'index ' || indexdef FROM pg_indexes WHERE schemaname = ?",
            "SELECT 'trigger ' || pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid WHERE c.relnamespace = ?::regnamespace AND NOT t.tgisinternal",
            "SELECT 'function ' || pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace = ?::regnamespace",
        ];
        if ($withGrants) {
            $queries[] = "SELECT 'grant ' || c.relname || ' ' || x.grantee::regrole::text || ' ' || x.privilege_type FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) x WHERE c.relnamespace = ?::regnamespace AND c.relkind IN ('r', 'p', 'S')";
            $queries[] = "SELECT 'schema-grant ' || x.grantee::regrole::text || ' ' || x.privilege_type FROM pg_namespace n CROSS JOIN LATERAL aclexplode(n.nspacl) x WHERE n.nspname = ?";
        }

        $lines = [];
        foreach ($queries as $query) {
            foreach ($this->db->fetchFirstColumn($query, [$schema]) as $line) {
                $lines[] = (string) $line;
            }
        }
        // Erst den längeren Namen (<schema>_cf), sonst bliebe von ihm nur ein Rest übrig.
        $cf = str_ends_with($schema, '_cf') ? $schema : $schema.'_cf';
        $dwh = substr($cf, 0, -3);
        $lines = array_map(static fn (string $line): string => (string) preg_replace(['/\b'.preg_quote($cf, '/').'\b/', '/\b'.preg_quote($dwh, '/').'\b/'], ['@@cf', '@@'], $line), $lines);
        sort($lines);

        return $lines;
    }

    public function testFormOffersTheMarketsOfTheTemplateWithGermanyPreselected(): void
    {
        $crawler = $this->client->request('GET', '/admin/tenants');

        self::assertSame(['de-AT', 'de-CH', 'de-DE', 'en-INT', 'fr-FR'], $crawler->filter('input[name="locales[]"]')->each(static fn ($node): string => (string) $node->attr('value')));
        self::assertCount(1, $crawler->filter('input[name="locales[]"][checked]'));
        self::assertSame('de-DE', $crawler->filter('input[name="locales[]"][checked]')->attr('value'));
    }

    public function testRewriteLeavesNoTemplateName(): void
    {
        $sql = 'CREATE TABLE tenant_template_cf.cf_tasks (); CREATE TABLE tenant_template.gsc (); -- tenant_template_cf_extra tenant_template2';

        self::assertSame('CREATE TABLE neu_cf.cf_tasks (); CREATE TABLE neu.gsc (); -- tenant_template_cf_extra tenant_template2', TenantProvisioner::rewriteSchemaNames($sql, 'neu'));
    }

    public function testStripDefaultPrivilegesKeepsEverythingElse(): void
    {
        $sql = "GRANT SELECT ON TABLE a.b TO x;\nALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh IN SCHEMA a GRANT SELECT ON TABLES TO y;\nCREATE TABLE a.c ();\n";

        self::assertSame("GRANT SELECT ON TABLE a.b TO x;\nCREATE TABLE a.c ();\n", TenantProvisioner::stripDefaultPrivileges($sql));
    }

    /**
     * @return iterable<string, array{string}>
     */
    public static function invalidSlugs(): iterable
    {
        yield 'Großbuchstaben' => ['Kunde'];
        yield 'Bindestrich' => ['a-b'];
        yield 'beginnt mit Ziffer' => ['1abc'];
        yield 'leer' => [''];
        yield 'Vorlage' => ['tenant_template'];
        yield 'Vorlage cf' => ['tenant_template_cf'];
        yield 'beginnt wie die Vorlage' => ['tenant_template_x'];
        yield 'Rechtestufe admin' => ['admin'];
        yield 'Rechtestufe reviewer' => ['reviewer'];
        yield 'Schema shared' => ['shared'];
        yield 'pg-Prefix' => ['pg_temp'];
        yield 'SQL' => ['a; drop schema x'];
        yield 'zu lang' => [str_repeat('a', 42)];
    }

    #[DataProvider('invalidSlugs')]
    public function testInvalidSlugIsRejected(string $slug): void
    {
        self::assertFalse(TenantProvisioner::isValidSlug($slug));
    }

    public function testDemoIsAValidName(): void
    {
        // Seit #321 ist demo kein Referenz-Schema mehr, sondern ein Mandant wie jeder andere.
        self::assertTrue(TenantProvisioner::isValidSlug('demo'));
    }

    public function testCreateClonesTheTemplateWithStartData(): void
    {
        $this->create(self::SLUG, ['de-DE']);

        self::assertResponseRedirects('/admin/tenants/'.self::SLUG.'/credentials');
        self::assertTrue($this->tenantExists(self::SLUG));

        foreach ([[TenantProvisioner::TEMPLATE_DWH, self::SLUG], [TenantProvisioner::TEMPLATE_CF, self::SLUG.'_cf']] as [$template, $clone]) {
            self::assertNotEmpty($this->tables($template));
            self::assertSame($this->tables($template), $this->tables($clone), 'Tabellen von '.$clone);
            // Spalten, Constraints, Indizes, Trigger, Funktionen und Rechte sind gleich
            self::assertSame($this->signature($template, true), $this->signature($clone, true), 'Aufbau von '.$clone);
        }

        // Keine Arbeitsdaten.
        foreach (['cf_tasks', 'content_drafts', 'content_backups', 'cf_term_context', 'cf_seo_opportunities'] as $table) {
            self::assertSame(0, (int) $this->db->fetchOne('SELECT count(*) FROM '.self::SLUG.'_cf.'.$table), $table);
        }

        // Allgemeine Startdaten.
        foreach (self::SEED_TABLES as $table) {
            $expected = (int) $this->db->fetchOne('SELECT count(*) FROM tenant_template_cf.'.$table);
            self::assertGreaterThan(0, $expected, $table.' in der Vorlage');
            self::assertSame($expected, (int) $this->db->fetchOne('SELECT count(*) FROM '.self::SLUG.'_cf.'.$table), $table);
        }
        self::assertSame(['de-DE'], $this->db->fetchFirstColumn('SELECT locale FROM '.self::SLUG.'_cf.cf_locale_map'));
        self::assertSame(['de-DE'], $this->db->fetchFirstColumn('SELECT locale FROM '.self::SLUG.'_cf.market_profiles'));
        self::assertNull($this->db->fetchOne('SELECT sw_language_id FROM '.self::SLUG.'_cf.cf_locale_map'));
        self::assertSame(0, (int) $this->db->fetchOne("SELECT count(*) FROM tenant_template_cf.market_profiles WHERE glossary::text <> '{}'"), 'Glossar in der Vorlage');
        self::assertSame(0, (int) $this->db->fetchOne("SELECT count(*) FROM tenant_template_cf.field_templates WHERE erlebniswelt <> ''"), 'entdeckte Erlebniswelt-Vorlagen in der Vorlage');
    }

    /**
     * @return iterable<string, array{string}>
     */
    public static function structureChanges(): iterable
    {
        yield 'zusätzliche Spalte' => ['ALTER TABLE %s_cf.cf_tasks ADD COLUMN zz_extra text'];
        yield 'zusätzlicher Index' => ['CREATE INDEX zz_probe_idx ON %s_cf.cf_tasks (status)'];
        yield 'fehlendes Recht' => ['REVOKE SELECT ON %s_cf.cf_tasks FROM cf_app'];
        yield 'fehlender Trigger' => ['DROP TRIGGER trg_cf_tasks_status_history ON %s_cf.cf_tasks'];
    }

    #[DataProvider('structureChanges')]
    public function testTheStructureComparisonSeesDifferences(string $change): void
    {
        $this->create(self::SLUG, ['de-DE']);
        $template = $this->signature(TenantProvisioner::TEMPLATE_CF, true);
        self::assertGreaterThan(300, \count($template), 'der Fingerabdruck ist nicht leer');
        self::assertSame($template, $this->signature(self::SLUG.'_cf', true));

        $this->db->executeStatement(\sprintf($change, self::SLUG));

        self::assertNotSame($template, $this->signature(self::SLUG.'_cf', true));
    }

    public function testCloneGetsItsOwnSequencesAndDefaults(): void
    {
        $this->create(self::SLUG, ['de-DE']);

        // Eigene Sequenz statt der der Vorlage
        self::assertStringContainsString(self::SLUG.'_cf.', (string) $this->db->fetchOne("SELECT column_default FROM information_schema.columns WHERE table_schema = ? AND table_name = 'cf_tasks' AND column_name = 'id'", [self::SLUG.'_cf']));
        // Der Mandantenname als Spaltenvorgabe wird mit umgeschrieben
        self::assertStringContainsString("'".self::SLUG."'", (string) $this->db->fetchOne("SELECT column_default FROM information_schema.columns WHERE table_schema = ? AND table_name = 'cf_tasks' AND column_name = 'tenant'", [self::SLUG.'_cf']));
        // Neue Zeile ohne Kollision mit den kopierten Startdaten
        $this->db->executeStatement(\sprintf("INSERT INTO %s_cf.field_blocklist (pattern, match_on, reason) VALUES ('zz_probe', 'field_key', 'Test')", self::SLUG));
        self::assertSame(1, (int) $this->db->fetchOne(\sprintf("SELECT count(*) FROM %s_cf.field_blocklist WHERE pattern = 'zz_probe'", self::SLUG)));
    }

    public function testCloneGetsTheDefaultPrivilegesOfTheTemplate(): void
    {
        $this->create(self::SLUG, ['de-DE']);

        $count = fn (string $schema): int => (int) $this->db->fetchOne('SELECT count(*) FROM pg_default_acl WHERE defaclnamespace = ?::regnamespace', [$schema]);
        self::assertGreaterThan(0, $count(TenantProvisioner::TEMPLATE_DWH));
        self::assertSame($count(TenantProvisioner::TEMPLATE_DWH), $count(self::SLUG));
        self::assertSame($count(TenantProvisioner::TEMPLATE_CF), $count(self::SLUG.'_cf'));
    }

    public function testSeveralMarkets(): void
    {
        $this->create(self::SLUG, ['de-DE', 'de-AT', 'de-CH', 'en-INT']);

        self::assertSame(['de-AT', 'de-CH', 'de-DE', 'en-INT'], $this->db->fetchFirstColumn('SELECT locale FROM '.self::SLUG.'_cf.cf_locale_map ORDER BY locale'));
        self::assertSame(['de-AT', 'de-CH', 'de-DE', 'en-INT'], $this->db->fetchFirstColumn('SELECT locale FROM '.self::SLUG.'_cf.market_profiles ORDER BY locale'));
    }

    public function testFrenchMarketGetsItsStartDataAndTakesTasks(): void
    {
        $this->create(self::SLUG, ['fr-FR']);

        self::assertSame(['fr-FR'], $this->db->fetchFirstColumn('SELECT locale FROM '.self::SLUG.'_cf.cf_locale_map'));
        self::assertSame(['fr'], $this->db->fetchFirstColumn('SELECT sales_channel FROM '.self::SLUG.'_cf.market_profiles'));
        self::assertStringContainsString('Französisch', (string) $this->db->fetchOne('SELECT extra_prompt FROM '.self::SLUG.'_cf.market_profiles'));
        // The locale CHECK rules of the clone let a French task through.
        $this->db->executeStatement(\sprintf("INSERT INTO %s_cf.cf_tasks (locale, url, status, cms_type) VALUES ('fr-FR', 'https://example.test/', 'open', 'shopware_product')", self::SLUG));
        self::assertSame(1, (int) $this->db->fetchOne(\sprintf("SELECT count(*) FROM %s_cf.cf_tasks WHERE locale = 'fr-FR'", self::SLUG)));
    }

    public function testNoMarketIsRejected(): void
    {
        $this->create(self::SLUG, []);
        $this->client->followRedirect();

        self::assertSelectorTextContains('main', 'mindestens ein Markt');
        self::assertFalse($this->tenantExists(self::SLUG));
        self::assertSame([], $this->db->fetchFirstColumn('SELECT 1 FROM information_schema.schemata WHERE schema_name = ?', [self::SLUG]));
    }

    public function testUnknownMarketIsRejected(): void
    {
        $this->create(self::SLUG, ['xx-XX']);
        $this->client->followRedirect();

        self::assertSelectorTextContains('main', 'gibt es in der Vorlage nicht');
        self::assertFalse($this->tenantExists(self::SLUG));
        self::assertSame([], $this->db->fetchFirstColumn('SELECT 1 FROM information_schema.schemata WHERE schema_name = ?', [self::SLUG]));
    }

    public function testMissingTemplateGivesAClearMessage(): void
    {
        // Ohne Vorlage zeigt die Seite das Formular nicht mehr, der Token kommt deshalb vorher.
        $token = $this->token();
        $this->db->executeStatement('ALTER SCHEMA tenant_template RENAME TO tenant_template_weg');

        $this->create(self::SLUG, ['de-DE'], 'Test Mandant', $token);
        $this->client->followRedirect();

        self::assertSelectorTextContains('main', 'Vorlage');
        self::assertFalse($this->tenantExists(self::SLUG));
    }

    public function testExistingSchemaRollsTheRegistryEntryBack(): void
    {
        $this->db->executeStatement('CREATE SCHEMA '.self::SLUG);
        $this->create(self::SLUG, ['de-DE']);
        $this->client->followRedirect();

        self::assertFalse($this->tenantExists(self::SLUG));
        self::assertSelectorTextContains('main', 'existiert bereits');
    }

    public function testTemplateNameIsRejected(): void
    {
        $this->create('tenant_template', ['de-DE']);
        $this->client->followRedirect();

        self::assertSelectorTextContains('main', 'nicht erlaubt');
        self::assertFalse($this->tenantExists('tenant_template'));
    }

    public function testWrongTokenIsRejected(): void
    {
        $this->client->request('POST', '/admin/tenants/new', ['_token' => 'falsch', 'slug' => self::SLUG, 'display_name' => 'x', 'locales' => ['de-DE']]);

        self::assertResponseStatusCodeSame(403);
        self::assertFalse($this->tenantExists(self::SLUG));
    }

    public function testReviewerCanNotCreate(): void
    {
        $this->client->loginUser(new KaiguruUser('2', 'Rev', 'r@example.test', null, ['demo'], ['reviewer']));
        $this->client->request('POST', '/admin/tenants/new', ['_token' => 'x', 'slug' => self::SLUG, 'display_name' => 'x', 'locales' => ['de-DE']]);

        self::assertResponseStatusCodeSame(403);
    }

    /**
     * Wie in Produktion: die App läuft dort als cf_review und darf viele Tabellen eines echten
     * Mandanten nicht lesen und ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh nicht ausführen. Der Test
     * verbindet sich deshalb wirklich als diese Rolle.
     */
    public function testProvisioningWorksWithTheLeastPrivilegeAppRole(): void
    {
        $params = $this->db->getParams();
        try {
            $appConnection = DriverManager::getConnection([...$params, 'user' => 'cf_review', 'password' => 'local_only']);
            $appConnection->executeQuery('SELECT 1');
        } catch (\Throwable) {
            self::markTestSkipped('Kein Login als cf_review mit dem Passwort aus tools/schema_laden.sh möglich.');
        }

        (new TenantProvisioner($appConnection))->provision(self::SLUG_APP_ROLE, ['de-DE', 'de-AT']);

        self::assertSame($this->tables(TenantProvisioner::TEMPLATE_CF), $this->tables(self::SLUG_APP_ROLE.'_cf'));
        // Der Eigentümer ist hier cf_review statt des Betreibers, die Rechte-Einträge des Eigentümers
        // unterscheiden sich deshalb. Der Aufbau ist gleich.
        self::assertSame($this->signature(TenantProvisioner::TEMPLATE_CF, false), $this->signature(self::SLUG_APP_ROLE.'_cf', false));
        self::assertSame($this->signature(TenantProvisioner::TEMPLATE_DWH, false), $this->signature(self::SLUG_APP_ROLE, false));
        self::assertSame(['de-AT', 'de-DE'], $this->db->fetchFirstColumn('SELECT locale FROM '.self::SLUG_APP_ROLE.'_cf.cf_locale_map ORDER BY locale'));
        self::assertGreaterThan(0, (int) $this->db->fetchOne('SELECT count(*) FROM '.self::SLUG_APP_ROLE.'_cf.prompt_texts'));
        // Die Rechte der Rollen aus dem Dump sind da, die Standardrechte für künftige Tabellen auch.
        self::assertTrue((bool) $this->db->fetchOne("SELECT has_table_privilege('cf_app', ?, 'SELECT')", [self::SLUG_APP_ROLE.'_cf.cf_tasks']));
        self::assertTrue((bool) $this->db->fetchOne("SELECT has_table_privilege('cf_app', ?, 'INSERT')", [self::SLUG_APP_ROLE.'_cf.cf_tasks']));
        self::assertGreaterThan(0, (int) $this->db->fetchOne('SELECT count(*) FROM pg_default_acl WHERE defaclnamespace = ?::regnamespace', [self::SLUG_APP_ROLE.'_cf']));
    }

    public function testDefaultAclFunctionRefusesForeignSchemas(): void
    {
        $params = $this->db->getParams();
        try {
            $appConnection = DriverManager::getConnection([...$params, 'user' => 'cf_review', 'password' => 'local_only']);
            $appConnection->executeQuery('SELECT 1');
        } catch (\Throwable) {
            self::markTestSkipped('Kein Login als cf_review mit dem Passwort aus tools/schema_laden.sh möglich.');
        }

        // demo gehört dem Betreiber, nicht cf_review.
        $this->expectException(\Throwable::class);
        $appConnection->executeQuery("SELECT shared.apply_template_default_acls('demo')");
    }

    public function testProvisionerRefusesAnUnknownMarketDirectly(): void
    {
        $this->expectException(TenantProvisionException::class);
        (new TenantProvisioner($this->db))->provision(self::SLUG, ['xx-XX']);
    }
}
