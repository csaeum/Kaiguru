<?php

declare(strict_types=1);

namespace App\Crypto;

/**
 * Fernet-Verschlüsselung, kompatibel mit Pythons `cryptography.fernet.Fernet`.
 *
 * Die Mandanten-Zugangsdaten in `shared.tenant_credentials` werden von den
 * Python-Diensten (Pipelines, Agenten) mit Fernet verschlüsselt. Diese Klasse
 * setzt dasselbe Format nur mit ext-openssl um, damit die Symfony-App die Werte
 * lesen und schreiben kann, ohne ein zusätzliches Composer-Paket.
 *
 * Token-Aufbau (base64url): 0x80 | Zeitstempel (8 Byte, Big Endian) | IV (16 Byte)
 * | Chiffretext (AES-128-CBC, PKCS7) | HMAC-SHA256 (32 Byte) über alles davor.
 *
 * Wie in Python ohne `ttl`-Argument wird das Alter des Tokens nicht geprüft.
 *
 * @see https://github.com/fernet/spec/blob/master/Spec.md
 */
final class Fernet
{
    private const VERSION = "\x80";
    private const IV_LENGTH = 16;
    private const HMAC_LENGTH = 32;
    private const HEADER_LENGTH = 1 + 8 + self::IV_LENGTH;

    private readonly string $signingKey;
    private readonly string $encryptionKey;

    /**
     * @param string $key Schlüssel im Python-Format: 32 Byte, base64url-kodiert
     *                    (Inhalt von TENANT_CREDENTIALS_ENCRYPTION_KEY)
     *
     * @throws \InvalidArgumentException wenn der Schlüssel nicht 32 Byte lang ist
     */
    public function __construct(string $key)
    {
        $raw = self::base64UrlDecode(trim($key));
        if ($raw === null || strlen($raw) !== 32) {
            throw new \InvalidArgumentException('Fernet key must be 32 url-safe base64-encoded bytes.');
        }

        $this->signingKey = substr($raw, 0, 16);
        $this->encryptionKey = substr($raw, 16, 16);
    }

    /**
     * Verschlüsselt einen Klartext und liefert das Token als ASCII-String.
     */
    public function encrypt(string $plaintext): string
    {
        return $this->encryptWith($plaintext, time(), random_bytes(self::IV_LENGTH));
    }

    /**
     * Entschlüsselt ein Token.
     *
     * @throws InvalidTokenException bei falschem Schlüssel, beschädigtem oder manipuliertem Token
     */
    public function decrypt(string $token): string
    {
        $data = self::base64UrlDecode(trim($token));
        if ($data === null || strlen($data) < self::HEADER_LENGTH + 16 + self::HMAC_LENGTH) {
            throw new InvalidTokenException('Token is not valid base64 or too short.');
        }
        if ($data[0] !== self::VERSION) {
            throw new InvalidTokenException('Unsupported token version.');
        }

        $signed = substr($data, 0, -self::HMAC_LENGTH);
        $hmac = substr($data, -self::HMAC_LENGTH);
        // Constant-time compare before touching the ciphertext.
        if (!hash_equals(hash_hmac('sha256', $signed, $this->signingKey, true), $hmac)) {
            throw new InvalidTokenException('HMAC mismatch (wrong key or tampered token).');
        }

        $iv = substr($signed, 9, self::IV_LENGTH);
        $ciphertext = substr($signed, self::HEADER_LENGTH);
        if (strlen($ciphertext) % 16 !== 0) {
            throw new InvalidTokenException('Ciphertext length is not a multiple of the block size.');
        }

        $plaintext = openssl_decrypt($ciphertext, 'aes-128-cbc', $this->encryptionKey, OPENSSL_RAW_DATA, $iv);
        if ($plaintext === false) {
            throw new InvalidTokenException('Decryption failed (invalid padding).');
        }

        return $plaintext;
    }

    /**
     * Deterministische Variante für Tests gegen die Spezifikations-Testvektoren.
     */
    private function encryptWith(string $plaintext, int $timestamp, string $iv): string
    {
        $ciphertext = openssl_encrypt($plaintext, 'aes-128-cbc', $this->encryptionKey, OPENSSL_RAW_DATA, $iv);
        if ($ciphertext === false) {
            throw new \RuntimeException('openssl_encrypt failed.');
        }

        $signed = self::VERSION . pack('J', $timestamp) . $iv . $ciphertext;
        $hmac = hash_hmac('sha256', $signed, $this->signingKey, true);

        // Python emits url-safe base64 with padding, keep it identical.
        return strtr(base64_encode($signed . $hmac), '+/', '-_');
    }

    private static function base64UrlDecode(string $value): ?string
    {
        $padded = $value . str_repeat('=', (4 - strlen($value) % 4) % 4);
        $decoded = base64_decode(strtr($padded, '-_', '+/'), true);

        return $decoded === false ? null : $decoded;
    }
}
