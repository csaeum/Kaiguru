<?php

declare(strict_types=1);

namespace App\Controller;

use KnpU\OAuth2ClientBundle\Client\ClientRegistry;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\Routing\Attribute\Route;

final class AuthController
{
    private const SCOPES = [
        'openid',
        'profile',
        'email',
        'urn:zitadel:iam:org:project:roles',
        'urn:zitadel:iam:user:resourceowner',
    ];

    #[Route('/login', name: 'login', methods: ['GET'])]
    public function login(ClientRegistry $clients): Response
    {
        return $clients->getClient('zitadel')->redirect(self::SCOPES, []);
    }

    #[Route('/auth/callback', name: 'auth_callback', methods: ['GET'])]
    public function callback(): never
    {
        throw new \LogicException('Handled by ZitadelAuthenticator.');
    }
}
