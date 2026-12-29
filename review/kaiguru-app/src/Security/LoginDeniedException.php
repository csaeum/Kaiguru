<?php

declare(strict_types=1);

namespace App\Security;

use Symfony\Component\Security\Core\Exception\CustomUserMessageAuthenticationException;

/**
 * Anmeldung bei Zitadel war erfolgreich, aber dem Nutzer fehlt eine Rolle für Kaiguru.
 */
final class LoginDeniedException extends CustomUserMessageAuthenticationException
{
}
