<?php

declare(strict_types=1);

namespace App\Security;

use App\Tenant\TenantRegistry;
use KnpU\OAuth2ClientBundle\Client\ClientRegistry;
use KnpU\OAuth2ClientBundle\Security\Authenticator\OAuth2Authenticator;
use Psr\Log\LoggerInterface;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\Routing\Generator\UrlGeneratorInterface;
use Symfony\Component\Security\Core\Authentication\Token\TokenInterface;
use Symfony\Component\Security\Core\Exception\AuthenticationException;
use Symfony\Component\Security\Core\Exception\CustomUserMessageAuthenticationException;
use Symfony\Component\Security\Http\Authenticator\Passport\Badge\UserBadge;
use Symfony\Component\Security\Http\Authenticator\Passport\Passport;
use Symfony\Component\Security\Http\Authenticator\Passport\SelfValidatingPassport;
use Symfony\Component\Security\Http\EntryPoint\AuthenticationEntryPointInterface;
use Twig\Environment;

/**
 * Rückweg von Zitadel. State und PKCE prüft der Client, die Rollen kommen vom Userinfo-Endpunkt
 * direkt über TLS, deshalb wird das ID-Token nicht zusätzlich ausgewertet.
 */
final class ZitadelAuthenticator extends OAuth2Authenticator implements AuthenticationEntryPointInterface
{
    public function __construct(
        private readonly ClientRegistry $clients,
        private readonly TenantRegistry $tenants,
        private readonly SessionUserFactory $users,
        private readonly UrlGeneratorInterface $urls,
        private readonly Environment $twig,
        private readonly LoggerInterface $logger,
    ) {
    }

    public function supports(Request $request): bool
    {
        return 'auth_callback' === $request->attributes->get('_route');
    }

    public function authenticate(Request $request): Passport
    {
        try {
            $client = $this->clients->getClient('zitadel');
            $claims = $client->fetchUserFromToken($this->fetchAccessToken($client))->toArray();
            $user = $this->users->create($claims, $this->tenants->activeSlugs());
        } catch (LoginDeniedException $exception) {
            throw $exception;
        } catch (\Throwable $exception) {
            // Whatever went wrong on the way back means: no login, never a 500.
            $this->logger->warning('OIDC callback failed', ['exception' => $exception]);

            throw new CustomUserMessageAuthenticationException('Login fehlgeschlagen.', [], 0, $exception);
        }

        return new SelfValidatingPassport(new UserBadge($user->getUserIdentifier(), static fn (): KaiguruUser => $user));
    }

    public function onAuthenticationSuccess(Request $request, TokenInterface $token, string $firewallName): Response
    {
        return new RedirectResponse($this->urls->generate('home'));
    }

    public function onAuthenticationFailure(Request $request, AuthenticationException $exception): Response
    {
        $denied = $exception instanceof LoginDeniedException;
        $this->logger->info('Login rejected', ['reason' => $exception->getMessageKey()]);

        return new Response(
            $this->twig->render('security/login_failed.html.twig', ['message' => $exception->getMessageKey()]),
            $denied ? Response::HTTP_FORBIDDEN : Response::HTTP_UNAUTHORIZED,
        );
    }

    public function start(Request $request, ?AuthenticationException $authException = null): Response
    {
        return new RedirectResponse($this->urls->generate('login'));
    }
}
