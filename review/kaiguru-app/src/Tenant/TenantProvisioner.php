<?php

declare(strict_types=1);

namespace App\Tenant;

use Doctrine\DBAL\Connection;

/**
 * Legt die beiden Schemas eines neuen Mandanten an, `<slug>` (Datenlager) und `<slug>_cf`
 * (Management-Ebene), als Klon der Vorlage `tenant_template` und `tenant_template_cf` (Issue #321).
 *
 * Die Vorlage ist kein echter Mandant. Sie hält die Struktur und allgemeine Startdaten (Prompts,
 * Standard-Feldvorlagen, Sperrliste, Crawl-Selektoren, Marktregeln) und wird mit
 * `deploy/build-tenant-template.sh` gebaut. Die Struktur kommt per `pg_dump --schema-only` aus der
 * Vorlage und wird auf den neuen Namen umgeschrieben. Das ist verlässlicher als
 * `CREATE TABLE ... (LIKE ...)`: dort teilen sich die bigserial-Spalten die Sequenzen des
 * Quell-Schemas, und Fremdschlüssel gingen verloren. Die Startdaten kopiert ein `INSERT ... SELECT`
 * in derselben Transaktion, nur für die gewählten Märkte. Schlägt etwas fehl, bleibt nichts zurück.
 * Eine Zeile in `shared.tenants` legt erst der Aufrufer an.
 *
 * Die App läuft als `cf_review` und darf `ALTER DEFAULT PRIVILEGES FOR ROLE seo_dwh` nicht selbst
 * ausführen. Diese Zeilen fehlen deshalb im Klon, `shared.apply_template_default_acls()` übernimmt
 * die Standardrechte der Vorlage stattdessen.
 */
final class TenantProvisioner
{
    public const TEMPLATE_DWH = 'tenant_template';
    public const TEMPLATE_CF = 'tenant_template_cf';

    /**
     * Namen, die schon als Schema belegt sind oder früher eine Rechtestufe waren. Die Stufen heißen
     * in Zitadel jetzt rolle_… und Mandanten tenant_…, ein Mandantenname kann also nicht mehr mit
     * einer Stufe kollidieren. Die alten Namen bleiben gesperrt, damit nichts verwechselt wird.
     */
    private const RESERVED = ['admin', 'reviewer', 'shared', 'public', 'information_schema'];

    /** Startdaten, die jeder neue Mandant vollständig bekommt. */
    private const SEED_TABLES = ['prompt_texts', 'field_blocklist', 'cf_crawl_selectors', 'field_templates'];

    /** Startdaten, die nur für die gewählten Märkte kopiert werden (Spalte `locale`). */
    private const MARKET_TABLES = ['cf_locale_map', 'market_profiles'];

    private const DUMP_TIMEOUT = 60;
    private const APPLY_TIMEOUT = 120;

    public function __construct(private readonly Connection $connection)
    {
    }

    public static function isValidSlug(string $slug): bool
    {
        return 1 === preg_match('/^[a-z_][a-z0-9_]{0,40}$/', $slug)
            && !str_starts_with($slug, 'pg_')
            && !str_starts_with($slug, self::TEMPLATE_DWH)
            && !\in_array($slug, self::RESERVED, true);
    }

    /**
     * Schreibt die Namen der Vorlage auf den Mandanten um. `\b` reicht ohne Rücksicht auf die
     * Reihenfolge: der Unterstrich zählt als Wortzeichen, deshalb trifft `\btenant_template\b` nie
     * innerhalb von `tenant_template_cf`.
     */
    public static function rewriteSchemaNames(string $sql, string $slug): string
    {
        $sql = (string) preg_replace('/\b'.self::TEMPLATE_CF.'\b/', $slug.'_cf', $sql);

        return (string) preg_replace('/\b'.self::TEMPLATE_DWH.'\b/', $slug, $sql);
    }

    /**
     * Entfernt `ALTER DEFAULT PRIVILEGES`. Diese Zeilen sind `FOR ROLE seo_dwh` geschrieben, die App
     * darf sie nicht ausführen. Ersatz ist `shared.apply_template_default_acls()`.
     */
    public static function stripDefaultPrivileges(string $sql): string
    {
        return (string) preg_replace('/^ALTER DEFAULT PRIVILEGES .*;\R/m', '', $sql);
    }

    public function templateExists(): bool
    {
        foreach ([self::TEMPLATE_DWH, self::TEMPLATE_CF] as $schema) {
            if ([] === $this->connection->fetchFirstColumn('SELECT 1 FROM information_schema.schemata WHERE schema_name = ?', [$schema])) {
                return false;
            }
        }

        return true;
    }

    /**
     * Märkte, aus denen beim Anlegen gewählt wird. Sie stehen in der Vorlage, ein neuer Markt kommt
     * also ohne Codeänderung in den Wizard.
     *
     * @return list<array{locale: string, label: string}>
     */
    public function availableMarkets(): array
    {
        if (!$this->templateExists()) {
            return [];
        }

        /** @var list<array{locale: string, label: string}> $rows */
        $rows = $this->connection->fetchAllAssociative(\sprintf('SELECT locale, COALESCE(label, locale) AS label FROM %s.cf_locale_map ORDER BY locale', self::TEMPLATE_CF));

        return $rows;
    }

    /**
     * @param list<string> $locales Märkte des Mandanten, mindestens einer, jeder muss in der Vorlage stehen
     *
     * @throws TenantProvisionException wenn der Name oder ein Markt nicht erlaubt ist, die Vorlage fehlt, ein Schema schon existiert oder pg_dump/psql scheitert
     */
    public function provision(string $slug, array $locales): void
    {
        if (!self::isValidSlug($slug)) {
            throw new TenantProvisionException(\sprintf('Der Name %s ist nicht erlaubt.', $slug));
        }
        if (!$this->templateExists()) {
            throw new TenantProvisionException('Die Vorlage für neue Mandanten fehlt. Der Betreiber baut sie mit deploy/build-tenant-template.sh.');
        }
        $locales = array_values(array_unique($locales));
        sort($locales);
        if ([] === $locales) {
            throw new TenantProvisionException('Es muss mindestens ein Markt gewählt sein.');
        }
        $known = array_column($this->availableMarkets(), 'locale');
        foreach ($locales as $locale) {
            if (!\in_array($locale, $known, true)) {
                throw new TenantProvisionException(\sprintf('Den Markt %s gibt es in der Vorlage nicht.', $locale));
            }
        }
        foreach ([$slug, $slug.'_cf'] as $schema) {
            if ([] !== $this->connection->fetchFirstColumn('SELECT 1 FROM information_schema.schemata WHERE schema_name = ?', [$schema])) {
                throw new TenantProvisionException(\sprintf('Das Schema %s existiert bereits.', $schema));
            }
        }

        $dump = $this->tempFile();
        try {
            $this->run(['pg_dump', ...$this->connectionArguments(), '--schema-only', '--no-owner', '-n', self::TEMPLATE_DWH, '-n', self::TEMPLATE_CF, '-f', $dump], self::DUMP_TIMEOUT);
            $sql = file_get_contents($dump);
            if (false === $sql || '' === $sql) {
                throw new TenantProvisionException('pg_dump hat nichts geliefert.');
            }
            // Die Startdaten kommen NACH dem Umschreiben dazu, sie lesen ja aus der Vorlage.
            file_put_contents($dump, self::stripDefaultPrivileges(self::rewriteSchemaNames($sql, $slug)).$this->seedSql($slug, $locales));
            $this->run(['psql', ...$this->connectionArguments(), '-v', 'ON_ERROR_STOP=1', '--single-transaction', '-q', '-f', $dump], self::APPLY_TIMEOUT);
        } finally {
            @unlink($dump);
        }
    }

    /**
     * @param list<string> $locales
     */
    private function seedSql(string $slug, array $locales): string
    {
        $in = implode(', ', array_map(fn (string $locale): string => $this->connection->quote($locale), $locales));
        $sql = "\n";
        foreach ([...self::SEED_TABLES, ...self::MARKET_TABLES] as $table) {
            $columns = $this->seedColumns($table);
            $where = \in_array($table, self::MARKET_TABLES, true) ? ' WHERE locale IN ('.$in.')' : '';
            $sql .= \sprintf("INSERT INTO %s_cf.%s (%s) SELECT %s FROM %s.%s%s;\n", $slug, $table, $columns, $columns, self::TEMPLATE_CF, $table, $where);
        }

        return $sql.\sprintf("SELECT shared.apply_template_default_acls(%s);\n", $this->connection->quote($slug));
    }

    /**
     * Spalten ohne Zähler: die neuen Zeilen bekommen frische Ids, eine Sequenz muss nicht nachgestellt werden.
     */
    private function seedColumns(string $table): string
    {
        $columns = $this->connection->fetchOne(
            "SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema = ? AND table_name = ? AND is_identity = 'NO' AND (column_default IS NULL OR column_default NOT LIKE 'nextval(%')",
            [self::TEMPLATE_CF, $table],
        );
        if (!\is_string($columns) || '' === $columns) {
            throw new TenantProvisionException(\sprintf('Die Tabelle %s fehlt in der Vorlage.', $table));
        }

        return $columns;
    }

    /**
     * @return list<string>
     */
    private function connectionArguments(): array
    {
        $params = $this->connection->getParams();

        return [
            '-h', (string) ($params['host'] ?? 'localhost'),
            '-p', (string) ($params['port'] ?? 5432),
            '-U', (string) ($params['user'] ?? ''),
            '-d', (string) ($params['dbname'] ?? ''),
        ];
    }

    private function tempFile(): string
    {
        $file = tempnam(sys_get_temp_dir(), 'kaiguru-tenant-');
        if (false === $file) {
            throw new TenantProvisionException('Keine temporäre Datei möglich.');
        }

        return $file;
    }

    /**
     * Führt ein Programm ohne Shell aus. Das Passwort geht über die Umgebung, nie über die Befehlszeile.
     *
     * @param list<string> $command
     */
    private function run(array $command, int $timeout): void
    {
        $params = $this->connection->getParams();
        $environment = ['PGPASSWORD' => (string) ($params['password'] ?? ''), 'PATH' => getenv('PATH') ?: '/usr/local/bin:/usr/bin:/bin'];
        $process = @proc_open($command, [0 => ['file', '/dev/null', 'r'], 1 => ['file', '/dev/null', 'w'], 2 => ['pipe', 'w']], $pipes, null, $environment);
        if (!\is_resource($process)) {
            throw new TenantProvisionException(\sprintf('%s lässt sich nicht starten.', $command[0]));
        }
        stream_set_blocking($pipes[2], false);

        $errors = '';
        $deadline = microtime(true) + $timeout;
        while (true) {
            $errors .= (string) stream_get_contents($pipes[2]);
            $status = proc_get_status($process);
            if (!$status['running']) {
                break;
            }
            if (microtime(true) > $deadline) {
                proc_terminate($process, 9);
                proc_close($process);
                throw new TenantProvisionException(\sprintf('%s hat nach %d Sekunden nicht geantwortet.', $command[0], $timeout));
            }
            usleep(50_000);
        }
        $errors .= (string) stream_get_contents($pipes[2]);
        fclose($pipes[2]);
        // proc_close() liefert nach proc_get_status() oft -1, deshalb gilt der Code aus dem Status.
        $exit = $status['exitcode'];
        proc_close($process);

        if (0 !== $exit) {
            throw new TenantProvisionException(\sprintf('%s fehlgeschlagen: %s', $command[0], mb_substr(trim($errors), 0, 500)));
        }
    }
}
