<?php

declare(strict_types=1);

namespace App\Task;

/**
 * Seitentypen einer Aufgabe. Die Vermutung aus der URL ist nur die Vorbelegung im Formular.
 */
final class CmsType
{
    public const LABELS = [
        'shopware_product' => 'Shopware Produkt',
        'shopware_category' => 'Shopware Kategorie',
        'shopware_glossary' => 'Shopware Glossar',
        'shopware_blog' => 'Shopware Blogpost',
        'sulu_page' => 'Sulu Seite',
        'sulu_blog' => 'Sulu Blog',
    ];

    public static function guess(?string $url): string
    {
        $path = (string) parse_url((string) $url, \PHP_URL_PATH);
        if (str_contains($path, '/stahlmagazin/')) {
            return 'shopware_blog';
        }

        $segments = array_values(array_filter(explode('/', $path), static fn (string $part): bool => '' !== $part));
        if ('k' !== ($segments[0] ?? null)) {
            return 'shopware_product';
        }

        return 'glossar' === ($segments[1] ?? null) ? 'shopware_glossary' : 'shopware_category';
    }
}
