<?php

declare(strict_types=1);

namespace App\Tenant;

/**
 * Märkte, die ein Mandant tatsächlich hat: die Zeilen seiner `cf_locale_map`, begrenzt auf die
 * bekannten Märkte aus {@see Market::CHANNELS}. Hat die Karte keine Zeile (Schema ohne Startdaten),
 * gelten alle bekannten Märkte, damit ein halb eingerichteter Mandant nicht ohne Auswahl dasteht.
 */
final class TenantMarkets
{
    /** @var array<string, array<string, string>> */
    private array $cache = [];

    public function __construct(private readonly TenantRegistry $registry)
    {
    }

    /**
     * Locale zu Sales-Channel, nur die Märkte des Mandanten.
     *
     * @return array<string, string>
     */
    public function map(string $tenant): array
    {
        if (isset($this->cache[$tenant])) {
            return $this->cache[$tenant];
        }

        $locales = array_column($this->registry->localeMap($tenant), 'locale');
        $map = array_intersect_key(Market::CHANNELS, array_flip($locales));

        return $this->cache[$tenant] = [] === $map ? Market::CHANNELS : $map;
    }

    /**
     * @return list<string> Sales-Channels, zum Beispiel `de`
     */
    public function channels(string $tenant): array
    {
        return array_values($this->map($tenant));
    }

    /**
     * Markt, den eine Seite ohne Angabe zeigt: der erste Markt des Mandanten (nicht fest `de`, ein Mandant
     * nur mit `fr-FR` hat keinen).
     */
    public function defaultChannel(string $tenant): string
    {
        return $this->channels($tenant)[0];
    }

    /**
     * @return list<string> Locales, zum Beispiel `de-DE`
     */
    public function locales(string $tenant): array
    {
        return array_keys($this->map($tenant));
    }
}
