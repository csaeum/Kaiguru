<?php

declare(strict_types=1);

namespace App\Url;

/**
 * Prüft, ob eine URL auf http oder https zeigt und einen Host hat.
 */
final class HttpUrl
{
    public static function isValid(?string $url): bool
    {
        if (null === $url || false === filter_var($url, \FILTER_VALIDATE_URL)) {
            return false;
        }

        return \in_array(strtolower((string) parse_url($url, \PHP_URL_SCHEME)), ['http', 'https'], true);
    }
}
