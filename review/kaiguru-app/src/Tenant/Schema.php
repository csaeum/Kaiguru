<?php

declare(strict_types=1);

namespace App\Tenant;

/**
 * Schemanamen je Mandant. Sie landen direkt im SQL, deshalb die Prüfung des Musters.
 */
final class Schema
{
    public static function cf(string $tenant): string
    {
        return self::checked($tenant.'_cf');
    }

    public static function dwh(string $tenant): string
    {
        return self::checked($tenant);
    }

    private static function checked(string $schema): string
    {
        if (1 !== preg_match('/^[a-z_][a-z0-9_]*$/', $schema)) {
            throw new \InvalidArgumentException('Invalid schema name.');
        }

        return $schema;
    }
}
