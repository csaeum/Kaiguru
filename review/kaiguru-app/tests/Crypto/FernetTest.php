<?php

declare(strict_types=1);

namespace App\Tests\Crypto;

use App\Crypto\Fernet;
use App\Crypto\InvalidTokenException;
use App\Crypto\TenantCredentialCipher;
use PHPUnit\Framework\TestCase;

/**
 * Prüft die offiziellen Fernet-Testvektoren. Der Abgleich mit Python liegt in tests/Interop/Fernet.
 */
final class FernetTest extends TestCase
{
    private const SPEC_KEY = 'cw_0x689RpI-jtRR7oE8h_eQsKImvJapLeSbXpwF4e4=';  // gitleaks:allow - public Fernet spec vector
    private const SPEC_TOKEN = 'gAAAAAAdwJ6wAAECAwQFBgcICQoLDA0ODy021cpGVWKZ_eEwCGM4BLLF_5CV9dOPmrhuVUPgJobwOz7JcbmrR64jVmpU4IwqDA==';

    public function testDecryptsSpecVector(): void
    {
        self::assertSame('hello', (new Fernet(self::SPEC_KEY))->decrypt(self::SPEC_TOKEN));
    }

    public function testRejectsManipulatedToken(): void
    {
        $this->expectException(InvalidTokenException::class);

        (new Fernet(self::SPEC_KEY))->decrypt(substr(self::SPEC_TOKEN, 0, -4).'AAA=');
    }

    public function testEmptyCredentialsStayAnObject(): void
    {
        $cipher = new TenantCredentialCipher(new Fernet(self::SPEC_KEY));
        $plain = (new Fernet(self::SPEC_KEY))->decrypt($cipher->encrypt([]));

        self::assertSame('{}', $plain);
    }
}
