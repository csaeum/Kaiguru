<?php

declare(strict_types=1);

namespace App\Opportunity;

/**
 * Ordnet die Opportunity-Typen den drei Reitern der Liste zu.
 *
 * Nur "improve" und "competitor" führen zu einer Aufgabe für die Text-Pipeline. Technische Funde
 * (kaputter Link, verwaiste Seite) sind kein Textthema, ihr "Keyword" ist zum Beispiel eine
 * Ziel-URL und würde als Suchbegriff im Briefing landen.
 */
final class OpportunityGroup
{
    public const IMPROVE = 'improve';
    public const TECHNICAL = 'technical';
    public const COMPETITOR = 'competitor';

    public const DEFAULT = self::IMPROVE;

    public const LABELS = [
        self::IMPROVE => 'Seite verbessern',
        self::COMPETITOR => 'Konkurrenz',
        self::TECHNICAL => 'Technische Fehler',
    ];

    public const TYPES = [
        self::IMPROVE => ['striking_distance', 'ctr_leak', 'cannibalization', 'informational_gap', 'blog_decline', 'ai_visibility_gap'],
        self::COMPETITOR => ['competitor_keyword_gap', 'ai_citation_gap'],
        self::TECHNICAL => ['broken_link', 'orphan_page'],
    ];

    /**
     * Unbekannte Werte fallen auf den Standardreiter zurück.
     */
    public static function normalize(?string $group): string
    {
        return null !== $group && isset(self::TYPES[$group]) ? $group : self::DEFAULT;
    }

    /**
     * @return list<string>
     */
    public static function types(string $group): array
    {
        return self::TYPES[self::normalize($group)];
    }

    /**
     * Nur diese Reiter dürfen eine Aufgabe anlegen.
     */
    public static function canCreateTask(string $group): bool
    {
        return self::TECHNICAL !== self::normalize($group);
    }
}
