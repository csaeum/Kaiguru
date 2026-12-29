<?php

declare(strict_types=1);

namespace App\Tests\Security;

use App\Security\ZitadelProvider;
use GuzzleHttp\Client;
use GuzzleHttp\Handler\MockHandler;
use GuzzleHttp\HandlerStack;
use GuzzleHttp\Psr7\Response;
use PHPUnit\Framework\TestCase;
use Psr\Http\Message\RequestInterface;

final class ZitadelProviderTest extends TestCase
{
    public function testTokenRequestUsesBasicAuthAndKeepsSecretOutOfBody(): void
    {
        $seen = null;
        $stack = HandlerStack::create(new MockHandler([
            new Response(200, ['Content-Type' => 'application/json'], '{"access_token":"t"}'),
        ]));
        $stack->push(static function (callable $next) use (&$seen): callable {
            return static function (RequestInterface $request, array $options) use (&$seen, $next) {
                $seen = $request;

                return $next($request, $options);
            };
        });

        $provider = new ZitadelProvider(
            ['issuer' => 'https://login.test/', 'clientId' => 'id', 'clientSecret' => 'geheim', 'redirectUri' => 'https://app.test/cb'],
            ['httpClient' => new Client(['handler' => $stack])],
        );
        $provider->getAccessToken('authorization_code', ['code' => 'c', 'code_verifier' => 'v']);

        self::assertInstanceOf(RequestInterface::class, $seen);
        self::assertSame('https://login.test/oauth/v2/token', (string) $seen->getUri());
        self::assertSame('Basic '.base64_encode('id:geheim'), $seen->getHeaderLine('Authorization'));
        $body = (string) $seen->getBody();
        self::assertStringNotContainsString('geheim', $body);
        self::assertStringContainsString('code_verifier=v', $body);
    }

    public function testEndpointsFollowTheIssuer(): void
    {
        $provider = new ZitadelProvider(['issuer' => 'https://login.test/']);

        self::assertSame('https://login.test/oauth/v2/authorize', $provider->getBaseAuthorizationUrl());
    }
}
