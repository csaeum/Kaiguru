<?php

declare(strict_types=1);

namespace App\Crypto;

/**
 * Gegenstück zu `review/cf-review/app/tenant_crypto.py`.
 *
 * Ein Zugangsdaten-Datensatz ist ein JSON-Objekt, das als Ganzes mit Fernet
 * verschlüsselt in `shared.tenant_credentials.encrypted_value` (bytea) liegt.
 */
final class TenantCredentialCipher
{
    public function __construct(private readonly Fernet $fernet)
    {
    }

    /**
     * @param array<string, mixed> $data
     */
    public function encrypt(array $data): string
    {
        // An empty PHP array would encode as "[]"; Python expects a dict.
        $json = $data === [] ? '{}' : json_encode($data, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE);

        return $this->fernet->encrypt($json);
    }

    /**
     * @return array<string, mixed>
     *
     * @throws InvalidTokenException wenn der Wert nicht entschlüsselt werden kann
     * @throws \UnexpectedValueException wenn der Inhalt kein JSON-Objekt ist
     */
    public function decrypt(string $blob): array
    {
        try {
            $data = json_decode($this->fernet->decrypt($blob), true, 512, JSON_THROW_ON_ERROR);
        } catch (\JsonException $e) {
            throw new \UnexpectedValueException('Decrypted credential is not valid JSON.', 0, $e);
        }
        if (!is_array($data)) {
            throw new \UnexpectedValueException('Decrypted credential is not a JSON object.');
        }

        return $data;
    }
}
