<?php

declare(strict_types=1);

namespace App\Tests\Security;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;
use Symfony\Component\HttpFoundation\Request;

final class LoginFlowTest extends WebTestCase
{
    /**
     * Der Nutzer wird bei jedem Request gegen die aktiven Mandanten geprüft, der Mandant muss also existieren.
     */
    private function ensureTenant(): void
    {
        static::getContainer()->get(Connection::class)->executeStatement(
            "INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING",
        );
    }

    public function testLoginRedirectsToZitadelWithPkceAndState(): void
    {
        $client = static::createClient();
        $client->request('GET', '/login');

        self::assertResponseRedirects();
        $location = (string) $client->getResponse()->headers->get('Location');
        self::assertStringContainsString('/oauth/v2/authorize', $location);
        self::assertStringContainsString('code_challenge_method=S256', $location);
        self::assertStringContainsString('state=', $location);
        self::assertStringContainsString('urn%3Azitadel%3Aiam%3Aorg%3Aproject%3Aroles', $location);
        self::assertStringContainsString('auth%2Fcallback', $location);
    }

    public function testForgedCallbackIsRejectedWithoutServerError(): void
    {
        $client = static::createClient();
        $client->request('GET', '/auth/callback?code=x&state=y');

        self::assertResponseStatusCodeSame(401);
        self::assertSelectorTextContains('p', 'Login fehlgeschlagen.');
        self::assertNull(static::getContainer()->get('security.token_storage')->getToken());
    }

    public function testEverythingUnlistedRequiresLogin(): void
    {
        static::createClient();
        $map = static::getContainer()->get('security.access_map');

        foreach (['/opportunities', '/tasks/1', '/admin/tenants', '/healthz/x'] as $path) {
            self::assertSame(['IS_AUTHENTICATED_FULLY'], $map->getPatterns(Request::create($path))[0], $path);
        }
        foreach (['/', '/healthz', '/login', '/auth/callback'] as $path) {
            self::assertSame(['PUBLIC_ACCESS'], $map->getPatterns(Request::create($path))[0], $path);
        }
    }

    public function testHomeShowsLoginOrRedirects(): void
    {
        $client = static::createClient();
        $client->request('GET', '/');
        self::assertSelectorTextContains('main a', 'Mit Zitadel anmelden');

        $this->ensureTenant();
        $client->loginUser(new KaiguruUser('1', 'Test Nutzer', null, null, ['demo'], ['main_user']));
        $client->request('GET', '/');
        self::assertResponseRedirects('/opportunities');
    }

    public function testProtectedPageSendsAnonymousToLogin(): void
    {
        $client = static::createClient();
        $client->request('GET', '/opportunities');

        self::assertResponseRedirects('/login');
    }

    public function testLogoutEndsTheSession(): void
    {
        $client = static::createClient();
        $this->ensureTenant();
        $client->loginUser(new KaiguruUser('1', 'Test Nutzer', null, null, ['demo'], ['main_user']));
        $crawler = $client->request('GET', '/opportunities');
        $client->request('GET', (string) $crawler->selectLink('Abmelden')->attr('href'));
        self::assertResponseRedirects('/');

        $client->followRedirect();
        self::assertSelectorTextContains('main a', 'Mit Zitadel anmelden');
    }
}
