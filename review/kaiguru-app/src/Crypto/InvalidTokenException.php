<?php

declare(strict_types=1);

namespace App\Crypto;

/**
 * Token lässt sich nicht entschlüsseln: falscher Schlüssel, beschädigt oder manipuliert.
 */
final class InvalidTokenException extends \RuntimeException
{
}
