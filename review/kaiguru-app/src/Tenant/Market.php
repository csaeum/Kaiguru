<?php

declare(strict_types=1);

namespace App\Tenant;

/**
 * Märkte: Locale der Aufgaben und Opportunities, Sales-Channel im Daten-Warehouse.
 */
final class Market
{
    public const CHANNELS = [
        'de-DE' => 'de',
        'de-AT' => 'at',
        'de-CH' => 'ch',
        'en-INT' => 'international',
        'fr-FR' => 'fr',
    ];
}
