<?php

declare(strict_types=1);

/*
 * PHP-Seite des Fernet-Interop-Tests (Issue #337, Schritt 0).
 *
 * Aufruf: php php_side.php <src-dir> <work-dir>
 * Entschlüsselt die Python-Tokens, prüft den Spezifikations-Testvektor und
 * die Fehlerfälle und schreibt eigene Tokens für die Gegenprüfung in Python.
 */

use App\Crypto\Fernet;
use App\Crypto\InvalidTokenException;
use App\Crypto\TenantCredentialCipher;

[, $srcDir, $workDir] = $argv;
require $srcDir . '/Crypto/InvalidTokenException.php';
require $srcDir . '/Crypto/Fernet.php';
require $srcDir . '/Crypto/TenantCredentialCipher.php';

function check(bool $condition, string $message): void
{
    if (!$condition) {
        fwrite(STDERR, "FAIL: $message\n");
        exit(1);
    }
}

function expectInvalid(callable $fn, string $message): void
{
    try {
        $fn();
    } catch (InvalidTokenException) {
        return;
    }
    check(false, $message);
}

// 1. Official spec vector: deterministic encryption must match byte for byte.
$spec = new Fernet('cw_0x689RpI-jtRR7oE8h_eQsKImvJapLeSbXpwF4e4=');
$specToken = 'gAAAAAAdwJ6wAAECAwQFBgcICQoLDA0ODy021cpGVWKZ_eEwCGM4BLLF_5CV9dOPmrhuVUPgJobwOz7JcbmrR64jVmpU4IwqDA==';
$encryptWith = new ReflectionMethod(Fernet::class, 'encryptWith');
check($encryptWith->invoke($spec, 'hello', 499162800, implode('', array_map('chr', range(0, 15)))) === $specToken, 'spec generate vector');
check($spec->decrypt($specToken) === 'hello', 'spec verify vector');

// 2. Decrypt everything Python produced.
$py = json_decode((string) file_get_contents($workDir . '/python_tokens.json'), true, 512, JSON_THROW_ON_ERROR);
$fernet = new Fernet($py['key']);
$cipher = new TenantCredentialCipher($fernet);
foreach ($py['credentials'] as $i => $item) {
    check($cipher->decrypt($item['token']) == $item['plain'], "python credential #$i");
}
foreach ($py['plaintexts'] as $i => $item) {
    check($fernet->decrypt($item['token']) === $item['plain'], "python plaintext #$i");
}

// 3. Failure cases must throw, never return garbage.
$token = $py['plaintexts'][1]['token'];
$raw = base64_decode(strtr($token, '-_', '+/'));
$flip = static fn (int $pos): string => strtr(base64_encode(substr_replace($raw, chr(ord($raw[$pos]) ^ 1), $pos, 1)), '+/', '-_');
expectInvalid(fn () => (new Fernet(rtrim(strtr(base64_encode(random_bytes(32)), '+/', '-_'), '=')))->decrypt($token), 'wrong key accepted');
expectInvalid(fn () => $fernet->decrypt($flip(20)), 'tampered IV accepted');
expectInvalid(fn () => $fernet->decrypt($flip(strlen($raw) - 40)), 'tampered ciphertext accepted');
expectInvalid(fn () => $fernet->decrypt($flip(strlen($raw) - 1)), 'tampered HMAC accepted');
expectInvalid(fn () => $fernet->decrypt('not a token'), 'garbage accepted');
expectInvalid(fn () => $fernet->decrypt(''), 'empty token accepted');

// 4. Produce tokens for the Python side.
$out = [
    'credentials' => array_map(static fn (array $i): array => ['plain' => $i['plain'], 'token' => $cipher->encrypt($i['plain'])], $py['credentials']),
    'plaintexts' => array_map(static fn (array $i): array => ['plain' => $i['plain'], 'token' => $fernet->encrypt($i['plain'])], $py['plaintexts']),
];
file_put_contents($workDir . '/php_tokens.json', json_encode($out, JSON_THROW_ON_ERROR));

echo sprintf("php: spec vectors OK, %d credentials + %d plaintexts from Python OK, 6 failure cases rejected\n", count($py['credentials']), count($py['plaintexts']));
