<?php

declare(strict_types=1);

namespace App\Tests\Url;

use App\Url\HttpUrl;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class HttpUrlTest extends TestCase
{
    /**
     * @return iterable<string, array{?string, bool}>
     */
    public static function cases(): iterable
    {
        yield 'https' => ['https://example.de/k/stahl', true];
        yield 'http' => ['http://example.org/', true];
        yield 'uppercase scheme' => ['HTTPS://example.org/', true];
        yield 'javascript' => ['javascript:alert(1)', false];
        yield 'javascript with host-like text' => ['javascript://example.org/%0Aalert(1)', false];
        yield 'data' => ['data:text/html,<script>alert(1)</script>', false];
        yield 'relative path' => ['/k/stahl', false];
        yield 'no scheme' => ['example.de', false];
        yield 'empty' => ['', false];
        yield 'null' => [null, false];
    }

    #[DataProvider('cases')]
    public function testOnlyHttpUrlsBecomeLinks(?string $url, bool $expected): void
    {
        self::assertSame($expected, HttpUrl::isValid($url));
    }
}
