<?php

declare(strict_types=1);

namespace App\Tenant;

/**
 * Klartext-Meldung zur Antwort des Sprach-Abgleichs von Agent 5.
 */
final class LanguageSyncMessage
{
    /**
     * @param array<mixed> $data
     */
    public static function format(array $data): string
    {
        $assigned = \is_array($data['zugeordnet'] ?? null) ? $data['zugeordnet'] : [];
        $changed = \is_array($data['geaendert'] ?? null) ? array_filter($data['geaendert'], is_string(...)) : [];
        $without = \is_array($data['ohne_treffer'] ?? null) ? array_filter($data['ohne_treffer'], is_string(...)) : [];

        if ([] !== $changed) {
            $message = \sprintf('Sprach-Abgleich: %d Zuordnung(en) aktualisiert (%s).', \count($changed), implode(', ', $changed));
        } elseif ([] !== $assigned) {
            $message = \sprintf('Sprach-Abgleich: alle %d Zuordnung(en) waren bereits aktuell.', \count($assigned));
        } else {
            $message = 'Sprach-Abgleich: keine Zuordnung gefunden.';
        }

        if ([] !== $without) {
            $codes = [];
            foreach (\is_array($data['shop_languages'] ?? null) ? $data['shop_languages'] : [] as $language) {
                if (\is_array($language) && isset($language['code']) && \is_string($language['code']) && '' !== $language['code']) {
                    $codes[] = $language['code'];
                }
            }
            // Bewusst keine Zuordnung statt einer geratenen: eine falsche UUID würde Inhalt in die Sprache eines anderen Marktes schreiben.
            $message .= \sprintf(' Ohne Treffer: %s. Im Shop gibt es nur: %s. Diese Märkte können erst nach Anlage der passenden Shopware-Sprache beschrieben werden.', implode(', ', $without), [] === $codes ? 'keine Sprachen' : implode(', ', $codes));
        }

        return $message;
    }
}
