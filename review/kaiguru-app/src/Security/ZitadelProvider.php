<?php

declare(strict_types=1);

namespace App\Security;

use League\OAuth2\Client\OptionProvider\HttpBasicAuthOptionProvider;
use League\OAuth2\Client\Provider\GenericProvider;

/**
 * OIDC-Anbindung an Zitadel. Die Zitadel-Applikationen stehen auf der
 * Token-Endpoint-Auth-Method "Basic", das Secret darf also nicht im Body stehen.
 */
final class ZitadelProvider extends GenericProvider
{
    /**
     * @param array<string, mixed> $options
     * @param array<string, mixed> $collaborators
     */
    public function __construct(array $options = [], array $collaborators = [])
    {
        $issuer = \is_string($options['issuer'] ?? null) ? rtrim($options['issuer'], '/') : '';

        parent::__construct($options + [
            'urlAuthorize' => $issuer.'/oauth/v2/authorize',
            'urlAccessToken' => $issuer.'/oauth/v2/token',
            'urlResourceOwnerDetails' => $issuer.'/oidc/v1/userinfo',
            'responseResourceOwnerId' => 'sub',
            'scopeSeparator' => ' ',
        ], $collaborators + ['optionProvider' => new HttpBasicAuthOptionProvider()]);
    }
}
