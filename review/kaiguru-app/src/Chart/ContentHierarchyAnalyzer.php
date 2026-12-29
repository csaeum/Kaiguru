<?php

declare(strict_types=1);

namespace App\Chart;

/**
 * Rechnet die Messwerte der Content-Hierarchie zu einer Übersicht je Seitentyp um: Median, Streuung
 * und Fundquote je Element, Ausreißer und fehlende Elemente. Reine Rechenlogik ohne Datenbankzugriff.
 *
 * Es gibt bewusst keine feste Pixel-Schwelle, die über „gut“ oder „schlecht“ entscheidet. Die
 * Spanne 2.400 bis 4.600 px stammt aus einer Studie zu Zitaten in Googles KI-Antworten und ist nur
 * ein typischer Bereich, kein Beleg für einen Cutoff. Ein Ausreißer ist relativ zu den Seiten
 * desselben Typs gemeint, nicht zu einer festen Grenze.
 *
 * @phpstan-type Row array{url: string, page_type: string, element: string, y: ?int, page_height: ?int, viewport_height: ?int}
 */
final class ContentHierarchyAnalyzer
{
    public const PAGE_TYPES = ['Produkt', 'Kategorie', 'Glossar', 'Blog-Beitrag'];

    /** Reihenfolge der Elemente in der Anzeige, ungefähr wie sie auf einer Seite aufeinander folgen. */
    public const ELEMENTS = [
        'h1' => 'H1',
        'first_paragraph' => 'Erster Absatz',
        'price' => 'Preis',
        'buy_button' => 'Kaufen-Knopf',
        'listing' => 'Produktliste',
        'faq' => 'FAQ',
    ];

    /** Typischer Bereich zitierter Inhalte in Pixeln (Studie, Orientierung und keine Regel). */
    public const TYPICAL_FROM = 2400;
    public const TYPICAL_TO = 4600;

    private const MAX_OUTLIERS = 30;

    /**
     * @param list<Row> $rows
     *
     * @return array{
     *     sections: list<array{page_type: string, pages: int, page_height: int, viewport_height: int, viewport_pos: float, typical_from: float, typical_to: float, elements: list<array{element: string, label: string, measured: int, found: int, median: ?int, min: ?int, max: ?int, below_fold: bool, pos: float, min_pos: float, max_pos: float}>}>,
     *     outliers: list<array{url: string, page_type: string, element: string, label: string, y: int, median: int}>,
     *     missing: list<array{url: string, page_type: string, element: string, label: string}>
     * }
     */
    public function analyze(array $rows): array
    {
        $byType = [];
        foreach ($rows as $row) {
            $byType[$row['page_type']][] = $row;
        }

        $sections = [];
        $outliers = [];
        $missing = [];
        foreach ($this->orderedTypes(array_keys($byType)) as $type) {
            $typeRows = $byType[$type];
            $pageHeights = [];
            $viewportHeights = [];
            $urls = [];
            $byElement = [];
            foreach ($typeRows as $row) {
                $urls[$row['url']] = true;
                if (null !== $row['page_height']) {
                    $pageHeights[$row['url']] = $row['page_height'];
                }
                if (null !== $row['viewport_height']) {
                    $viewportHeights[] = $row['viewport_height'];
                }
                $byElement[$row['element']][] = $row;
            }

            $viewport = [] === $viewportHeights ? 0 : (int) max($viewportHeights);
            $pageHeight = $this->median(array_values($pageHeights)) ?? 0;
            $maxY = 0;
            foreach ($typeRows as $row) {
                $maxY = max($maxY, $row['y'] ?? 0);
            }
            $scale = max($pageHeight, $maxY, $viewport, 1);

            $elements = [];
            foreach ($this->orderedElements(array_keys($byElement)) as $element) {
                $values = [];
                foreach ($byElement[$element] as $row) {
                    if (null === $row['y']) {
                        $missing[] = ['url' => $row['url'], 'page_type' => $type, 'element' => $element, 'label' => $this->label($element)];
                        continue;
                    }
                    $values[] = $row['y'];
                }
                $median = $this->median($values);
                if (null !== $median) {
                    $limit = max(2 * $median, $median + $viewport);
                    foreach ($byElement[$element] as $row) {
                        if (null !== $row['y'] && $row['y'] > $limit) {
                            $outliers[] = ['url' => $row['url'], 'page_type' => $type, 'element' => $element, 'label' => $this->label($element), 'y' => $row['y'], 'median' => $median];
                        }
                    }
                }
                $elements[] = [
                    'element' => $element,
                    'label' => $this->label($element),
                    'measured' => \count($byElement[$element]),
                    'found' => \count($values),
                    'median' => $median,
                    'min' => [] === $values ? null : min($values),
                    'max' => [] === $values ? null : max($values),
                    'below_fold' => null !== $median && $viewport > 0 && $median > $viewport,
                    'pos' => null === $median ? 0.0 : $this->percent($median, $scale),
                    'min_pos' => [] === $values ? 0.0 : $this->percent(min($values), $scale),
                    'max_pos' => [] === $values ? 0.0 : $this->percent(max($values), $scale),
                ];
            }

            $sections[] = [
                'page_type' => $type,
                'pages' => \count($urls),
                'page_height' => $pageHeight,
                'viewport_height' => $viewport,
                'viewport_pos' => $this->percent($viewport, $scale),
                'typical_from' => $this->percent(self::TYPICAL_FROM, $scale),
                'typical_to' => $this->percent(self::TYPICAL_TO, $scale),
                'elements' => $elements,
            ];
        }

        usort($outliers, static fn (array $a, array $b): int => ($b['y'] - $b['median']) <=> ($a['y'] - $a['median']));
        usort($missing, static fn (array $a, array $b): int => [$a['page_type'], $a['url'], $a['element']] <=> [$b['page_type'], $b['url'], $b['element']]);

        return ['sections' => $sections, 'outliers' => \array_slice($outliers, 0, self::MAX_OUTLIERS), 'missing' => $missing];
    }

    /**
     * @param list<int> $values
     */
    private function median(array $values): ?int
    {
        if ([] === $values) {
            return null;
        }
        sort($values);
        $count = \count($values);
        $middle = intdiv($count, 2);

        return 1 === $count % 2 ? $values[$middle] : (int) round(($values[$middle - 1] + $values[$middle]) / 2);
    }

    private function percent(int $value, int $scale): float
    {
        return round(min(100.0, max(0.0, $value / $scale * 100)), 1);
    }

    private function label(string $element): string
    {
        return self::ELEMENTS[$element] ?? $element;
    }

    /**
     * @param list<string|int> $types
     *
     * @return list<string>
     */
    private function orderedTypes(array $types): array
    {
        $types = array_map('strval', $types);
        usort($types, static function (string $a, string $b): int {
            $pa = array_search($a, self::PAGE_TYPES, true);
            $pb = array_search($b, self::PAGE_TYPES, true);

            return [false === $pa ? \count(self::PAGE_TYPES) : $pa, $a] <=> [false === $pb ? \count(self::PAGE_TYPES) : $pb, $b];
        });

        return $types;
    }

    /**
     * @param list<string|int> $elements
     *
     * @return list<string>
     */
    private function orderedElements(array $elements): array
    {
        $order = array_keys(self::ELEMENTS);
        $elements = array_map('strval', $elements);
        usort($elements, static function (string $a, string $b) use ($order): int {
            $pa = array_search($a, $order, true);
            $pb = array_search($b, $order, true);

            return [false === $pa ? \count($order) : $pa, $a] <=> [false === $pb ? \count($order) : $pb, $b];
        });

        return $elements;
    }
}
