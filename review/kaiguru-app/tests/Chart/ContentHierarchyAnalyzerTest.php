<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\ContentHierarchyAnalyzer;
use PHPUnit\Framework\TestCase;

/**
 * Content-Hierarchie: Median, Streuung, Ausreißer und fehlende Elemente ohne Datenbank.
 */
final class ContentHierarchyAnalyzerTest extends TestCase
{
    /**
     * @return array{url: string, page_type: string, element: string, y: ?int, page_height: ?int, viewport_height: ?int}
     */
    private function row(string $url, string $type, string $element, ?int $y, int $pageHeight = 4000): array
    {
        return ['url' => $url, 'page_type' => $type, 'element' => $element, 'y' => $y, 'page_height' => $pageHeight, 'viewport_height' => 768];
    }

    public function testMedianRangeAndFoundCountPerElement(): void
    {
        $rows = [
            $this->row('a', 'Produkt', 'h1', 400),
            $this->row('b', 'Produkt', 'h1', 500),
            $this->row('c', 'Produkt', 'h1', 600),
            $this->row('d', 'Produkt', 'h1', 700),
            $this->row('a', 'Produkt', 'faq', 1300),
            $this->row('b', 'Produkt', 'faq', null),
        ];

        $result = (new ContentHierarchyAnalyzer())->analyze($rows);

        self::assertCount(1, $result['sections']);
        $section = $result['sections'][0];
        self::assertSame('Produkt', $section['page_type']);
        self::assertSame(4, $section['pages']);
        self::assertSame(4000, $section['page_height']);
        self::assertSame(768, $section['viewport_height']);

        $elements = array_column($section['elements'], null, 'element');
        // even number of values: mean of the two middle ones
        self::assertSame(550, $elements['h1']['median']);
        self::assertSame([400, 700], [$elements['h1']['min'], $elements['h1']['max']]);
        self::assertSame([4, 4], [$elements['h1']['found'], $elements['h1']['measured']]);
        self::assertFalse($elements['h1']['below_fold']);
        self::assertSame([1, 2], [$elements['faq']['found'], $elements['faq']['measured']]);
        self::assertSame(1300, $elements['faq']['median']);
        self::assertTrue($elements['faq']['below_fold']);
        // position as percent of the page height (4000 px)
        self::assertSame(32.5, $elements['faq']['pos']);
    }

    public function testElementsFollowThePageOrderAndTypesTheTypeOrder(): void
    {
        $rows = [
            $this->row('x', 'Blog-Beitrag', 'faq', 3000),
            $this->row('x', 'Blog-Beitrag', 'h1', 100),
            $this->row('y', 'Produkt', 'buy_button', 700),
            $this->row('y', 'Produkt', 'h1', 400),
            $this->row('z', 'Kategorie', 'h1', 5000),
        ];

        $result = (new ContentHierarchyAnalyzer())->analyze($rows);

        self::assertSame(['Produkt', 'Kategorie', 'Blog-Beitrag'], array_column($result['sections'], 'page_type'));
        self::assertSame(['h1', 'faq'], array_column($result['sections'][2]['elements'], 'element'));
        self::assertSame(['h1', 'buy_button'], array_column($result['sections'][0]['elements'], 'element'));
    }

    public function testOutlierNeedsToBeFarBelowTheMedianAndAFullScreenDeeper(): void
    {
        $rows = [
            $this->row('a', 'Produkt', 'h1', 400),
            $this->row('b', 'Produkt', 'h1', 420),
            $this->row('c', 'Produkt', 'h1', 440),
            // more than double the median (420) but less than one screen deeper: no outlier
            $this->row('d', 'Produkt', 'h1', 900),
            // beyond median + viewport (1188) and beyond double: outlier
            $this->row('e', 'Produkt', 'h1', 1500),
        ];

        $result = (new ContentHierarchyAnalyzer())->analyze($rows);

        self::assertSame(['e'], array_column($result['outliers'], 'url'));
        self::assertSame(1500, $result['outliers'][0]['y']);
        self::assertSame(440, $result['outliers'][0]['median']);
        self::assertSame('H1', $result['outliers'][0]['label']);
    }

    public function testMissingElementsAreListedSeparatelyFromOutliers(): void
    {
        $rows = [
            $this->row('b', 'Produkt', 'faq', null),
            $this->row('a', 'Produkt', 'faq', null),
            $this->row('a', 'Produkt', 'h1', 400),
        ];

        $result = (new ContentHierarchyAnalyzer())->analyze($rows);

        self::assertSame([], $result['outliers']);
        self::assertSame(['a', 'b'], array_column($result['missing'], 'url'));
        self::assertSame('FAQ', $result['missing'][0]['label']);
        $faq = array_column($result['sections'][0]['elements'], null, 'element')['faq'];
        self::assertNull($faq['median']);
        self::assertSame([0, 2], [$faq['found'], $faq['measured']]);
    }

    public function testNoRowsGiveNoSections(): void
    {
        self::assertSame(['sections' => [], 'outliers' => [], 'missing' => []], (new ContentHierarchyAnalyzer())->analyze([]));
    }

    public function testScaleCoversTheDeepestValueAndPositionsStayWithinTheTrack(): void
    {
        // Category: the H1 sits far below the stored page height of a single page
        $rows = [
            $this->row('a', 'Kategorie', 'h1', 5400, 3000),
        ];

        $section = (new ContentHierarchyAnalyzer())->analyze($rows)['sections'][0];

        self::assertSame(100.0, $section['elements'][0]['pos']);
        self::assertLessThanOrEqual(100.0, $section['typical_to']);
        self::assertSame(round(768 / 5400 * 100, 1), $section['viewport_pos']);
    }
}
