<?php

declare(strict_types=1);

namespace App\Settings;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;

/**
 * Feldsteuerung: welche Felder Agent 3 erzeugt und Agent 5 in den Shop schreiben darf, dazu die
 * globale Sperrliste (`field_blocklist`). `field_templates.active` ist der einzige Schalter für
 * "Agent darf schreiben", ein gesperrtes Feld (`protected`) lässt sich nie darüber freigeben.
 */
final class FieldControlRepository
{
    public const MATCH_ON = ['field_key', 'type'];

    public function __construct(private readonly Connection $connection)
    {
    }

    /**
     * @return list<string>
     */
    public function erlebniswelten(string $tenant): array
    {
        return $this->connection->fetchFirstColumn(
            \sprintf("SELECT DISTINCT erlebniswelt FROM %s.field_templates WHERE erlebniswelt != '' ORDER BY erlebniswelt", Schema::cf($tenant)),
        );
    }

    /**
     * Ohne Erlebniswelt gilt nur die benannte Vorlage, die allgemeine (leere) Erlebniswelt wird nie gelistet.
     *
     * @return list<array<string, mixed>>
     */
    public function fields(string $tenant, ?string $erlebniswelt): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf(
                "SELECT id, erlebniswelt, field_key, label, instruction, active, protected, auto_discovered, target_kind, shopware_target
                 FROM %s.field_templates
                 WHERE erlebniswelt != '' AND (?::text IS NULL OR erlebniswelt = ?)
                 ORDER BY erlebniswelt, sort_order, field_key",
                Schema::cf($tenant),
            ),
            [$erlebniswelt, $erlebniswelt],
        );
    }

    /**
     * Gesperrte Felder bleiben unberührt, auch wenn jemand die ID direkt anspricht.
     */
    public function setActive(string $tenant, int $id, bool $active): bool
    {
        return $this->connection->executeStatement(
            \sprintf('UPDATE %s.field_templates SET active = ? WHERE id = ? AND protected IS NOT TRUE', Schema::cf($tenant)),
            [$active, $id],
            [ParameterType::BOOLEAN, ParameterType::INTEGER],
        ) > 0;
    }

    /**
     * Die Spalte ist NOT NULL, eine geleerte Anweisung wird deshalb als leerer Text gespeichert.
     */
    public function setInstruction(string $tenant, int $id, string $instruction): bool
    {
        return $this->connection->executeStatement(
            \sprintf('UPDATE %s.field_templates SET instruction = ? WHERE id = ?', Schema::cf($tenant)),
            [trim($instruction), $id],
        ) > 0;
    }

    /**
     * @return list<array<string, mixed>>
     */
    public function blocklist(string $tenant): array
    {
        return $this->connection->fetchAllAssociative(
            \sprintf('SELECT id, pattern, match_on, reason, active FROM %s.field_blocklist ORDER BY match_on, pattern', Schema::cf($tenant)),
        );
    }

    /**
     * Ein schon vorhandenes Muster wird wieder aktiv und bekommt die neue Begründung.
     */
    public function addBlock(string $tenant, string $pattern, string $matchOn, string $reason): void
    {
        $reason = trim($reason);
        $this->connection->executeStatement(
            \sprintf(
                'INSERT INTO %s.field_blocklist (pattern, match_on, reason, active) VALUES (?, ?, ?, true)
                 ON CONFLICT (match_on, pattern) DO UPDATE SET active = true, reason = EXCLUDED.reason',
                Schema::cf($tenant),
            ),
            [trim($pattern), $matchOn, '' === $reason ? null : $reason],
        );
    }

    /**
     * Sperrt vorhandene Felder sofort, die ein aktives Muster treffen (wie die Felderkennung von Agent 5:
     * Teilstring ohne Platzhalter, ohne Groß-/Kleinschreibung, gegen Shopware-Feldname und Feldschlüssel).
     * Es wird nur gesperrt, nie freigegeben: ein Muster nach Feldtyp trifft hier nicht, weil der Typ nicht
     * gespeichert ist, und eine entfernte Sperre hebt erst die erneute Felderkennung auf.
     *
     * @return int Anzahl neu gesperrter Felder
     */
    public function applyBlocklist(string $tenant): int
    {
        $cf = Schema::cf($tenant);

        return (int) $this->connection->executeStatement(
            \sprintf(
                "UPDATE %s.field_templates t SET protected = true, active = false
                 WHERE t.protected IS NOT TRUE AND EXISTS (
                     SELECT 1 FROM %s.field_blocklist b
                     WHERE b.active AND b.match_on = 'field_key' AND btrim(b.pattern, '%%') != ''
                       AND (strpos(lower(coalesce(t.shopware_target, '')), lower(btrim(b.pattern, '%%'))) > 0
                         OR strpos(lower(t.field_key), lower(btrim(b.pattern, '%%'))) > 0))",
                $cf,
                $cf,
            ),
        );
    }

    public function setBlockActive(string $tenant, int $id, bool $active): bool
    {
        return $this->connection->executeStatement(
            \sprintf('UPDATE %s.field_blocklist SET active = ? WHERE id = ?', Schema::cf($tenant)),
            [$active, $id],
            [ParameterType::BOOLEAN, ParameterType::INTEGER],
        ) > 0;
    }

    public function deleteBlock(string $tenant, int $id): bool
    {
        return $this->connection->executeStatement(
            \sprintf('DELETE FROM %s.field_blocklist WHERE id = ?', Schema::cf($tenant)),
            [$id],
        ) > 0;
    }
}
