<?php

declare(strict_types=1);

namespace App\Tenant;

use App\Crypto\TenantCredentialCipher;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;

/**
 * Zugangsdaten je Mandant und Dienst in `shared.tenant_credentials`. Ein Dienst ist ein JSON-Objekt,
 * als Ganzes mit Fernet verschlüsselt. Geändert wird immer nur ein Feld, alle anderen bleiben
 * unverändert (Lehre aus dem Vorfall #241).
 */
final class CredentialStore
{
    public function __construct(
        private readonly Connection $connection,
        private readonly TenantCredentialCipher $cipher,
    ) {
    }

    /**
     * Dienste mit Speicherzeitpunkt, ohne die verschlüsselten Werte zu laden.
     *
     * @return array<string, string> Dienst => letzte Änderung
     */
    public function configuredServices(string $tenant): array
    {
        /** @var array<string, string> $rows */
        $rows = $this->connection->fetchAllKeyValue('SELECT service, updated_at FROM shared.tenant_credentials WHERE tenant_slug = ?', [$tenant]);

        return $rows;
    }

    /**
     * @return array<string, mixed>|null
     */
    public function get(string $tenant, string $service): ?array
    {
        $blob = $this->connection->fetchOne('SELECT encrypted_value FROM shared.tenant_credentials WHERE tenant_slug = ? AND service = ?', [$tenant, $service]);
        if (false === $blob) {
            return null;
        }

        return $this->cipher->decrypt(\is_resource($blob) ? (string) stream_get_contents($blob) : (string) $blob);
    }

    /**
     * Zeitpunkt der letzten Speicherung je Feld. Leer bei Altbestand.
     *
     * @return array<string, string>
     */
    public function fieldTimestamps(string $tenant, string $service): array
    {
        $json = $this->connection->fetchOne('SELECT field_updated_at FROM shared.tenant_credentials WHERE tenant_slug = ? AND service = ?', [$tenant, $service]);
        if (!\is_string($json)) {
            return [];
        }
        /** @var array<string, string> $decoded */
        $decoded = json_decode($json, true) ?: [];

        return $decoded;
    }

    /**
     * Liest, ändert genau ein Feld und schreibt zurück, in einer Transaktion mit Zeilensperre.
     */
    public function setField(string $tenant, string $service, string $field, mixed $value): void
    {
        $this->connection->transactional(function () use ($tenant, $service, $field, $value): void {
            $blob = $this->connection->fetchOne('SELECT encrypted_value FROM shared.tenant_credentials WHERE tenant_slug = ? AND service = ? FOR UPDATE', [$tenant, $service]);
            $data = false === $blob ? [] : $this->cipher->decrypt(\is_resource($blob) ? (string) stream_get_contents($blob) : (string) $blob);
            $data[$field] = $value;

            $this->connection->executeStatement(
                'INSERT INTO shared.tenant_credentials (tenant_slug, service, encrypted_value, updated_at, field_updated_at)
                 VALUES (:tenant, :service, :value, clock_timestamp(), jsonb_build_object(CAST(:field AS text), clock_timestamp()))
                 ON CONFLICT (tenant_slug, service) DO UPDATE SET
                    encrypted_value = EXCLUDED.encrypted_value,
                    updated_at = clock_timestamp(),
                    field_updated_at = shared.tenant_credentials.field_updated_at || jsonb_build_object(CAST(:field AS text), clock_timestamp())',
                ['tenant' => $tenant, 'service' => $service, 'value' => $this->cipher->encrypt($data), 'field' => $field],
                ['value' => ParameterType::LARGE_OBJECT],
            );
        });
    }
}
