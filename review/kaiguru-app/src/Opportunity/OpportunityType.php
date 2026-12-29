<?php

declare(strict_types=1);

namespace App\Opportunity;

/**
 * Anzeigenamen der Opportunity-Typen.
 */
final class OpportunityType
{
    public const LABELS = [
        'striking_distance' => 'Nahe Top-Positionen',
        'ctr_leak' => 'CTR-Schwäche',
        'cannibalization' => 'Kannibalisierung',
        'blog_decline' => 'Blog-Rückgang',
        'informational_gap' => 'Informations-Lücke',
        'orphan_page' => 'Verwaiste Seite',
        'broken_link' => 'Kaputter externer Link',
        'ai_citation_gap' => 'KI-Zitat-Lücke',
        'competitor_keyword_gap' => 'Konkurrenz-Lücke',
        'ai_visibility_gap' => 'KI-Sichtbarkeitslücke',
    ];

    public static function label(string $type): string
    {
        return self::LABELS[$type] ?? ucfirst(str_replace('_', ' ', $type));
    }
}
