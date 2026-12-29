<?php

declare(strict_types=1);

namespace App\Chart;

use Symfony\UX\Chartjs\Builder\ChartBuilderInterface;
use Symfony\UX\Chartjs\Model\Chart;

/**
 * Gemeinsamer Aufbau der Liniendiagramme (Tagesverläufe, optional zweite Achse rechts).
 */
final class LineChartFactory
{
    /** Up to this many values a series gets visible point markers. */
    private const SPARSE_POINTS = 20;

    private const COLORS = ['#2563eb', '#16a34a', '#f59e0b', '#dc2626', '#7c3aed', '#0891b2', '#db2777', '#65a30d'];

    public function __construct(private readonly ChartBuilderInterface $charts)
    {
    }

    /**
     * @param list<string>                                                                    $labels  Tage, aufsteigend
     * @param list<array{label: string, data: list<?float>, color?: string, axis?: 'y'|'y1'}> $series
     */
    public function create(array $labels, array $series, string $leftTitle, ?string $rightTitle = null, bool $reverseRight = false): Chart
    {
        $datasets = [];
        foreach ($series as $i => $s) {
            $color = $s['color'] ?? self::COLORS[$i % \count(self::COLORS)];
            $dataset = ['label' => $s['label'], 'data' => $s['data'], 'borderColor' => $color, 'backgroundColor' => $color, 'yAxisID' => $s['axis'] ?? 'y'];
            // Weekly or monthly series have few points; without markers a single point would not be visible at all.
            if (\count(array_filter($s['data'], static fn (?float $v): bool => null !== $v)) <= self::SPARSE_POINTS) {
                $dataset['pointRadius'] = 3;
            }
            $datasets[] = $dataset;
        }

        $scales = ['y' => ['position' => 'left', 'beginAtZero' => true, 'title' => ['display' => true, 'text' => $leftTitle]]];
        if (null !== $rightTitle) {
            $scales['y1'] = ['position' => 'right', 'beginAtZero' => !$reverseRight, 'reverse' => $reverseRight, 'grid' => ['drawOnChartArea' => false], 'title' => ['display' => true, 'text' => $rightTitle]];
        }

        $chart = $this->charts->createChart(Chart::TYPE_LINE);
        $chart->setData(['labels' => $labels, 'datasets' => $datasets]);
        $chart->setOptions([
            'maintainAspectRatio' => false,
            'animation' => false,
            'spanGaps' => true,
            'interaction' => ['mode' => 'index', 'intersect' => false],
            'elements' => ['point' => ['radius' => 0, 'hoverRadius' => 4], 'line' => ['borderWidth' => 2]],
            'scales' => $scales,
        ]);

        return $chart;
    }

    /**
     * Ordnet Werte je Tag den Labels zu, fehlende Tage bleiben leer.
     *
     * @param array<string, float> $byDay
     * @param list<string>         $labels
     *
     * @return list<?float>
     */
    public static function align(array $byDay, array $labels): array
    {
        return array_map(static fn (string $d): ?float => $byDay[$d] ?? null, $labels);
    }

    /**
     * Liegende Balken, ein Wert je Beschriftung (zum Beispiel Score je Domain).
     *
     * @param list<string> $labels
     * @param list<float>  $values
     */
    public function bars(array $labels, array $values, string $title, string $color = '#2563eb'): Chart
    {
        $chart = $this->charts->createChart(Chart::TYPE_BAR);
        $chart->setData(['labels' => $labels, 'datasets' => [['label' => $title, 'data' => $values, 'backgroundColor' => $color]]]);
        $chart->setOptions([
            'indexAxis' => 'y',
            'maintainAspectRatio' => false,
            'animation' => false,
            'plugins' => ['legend' => ['display' => false]],
            'scales' => ['x' => ['beginAtZero' => true, 'title' => ['display' => true, 'text' => $title]]],
        ]);

        return $chart;
    }

    /**
     * Macht aus „Name => Tag => Wert“ die gemeinsame Tagesachse und je Name eine Datenreihe.
     *
     * @param array<string, array<string, float>> $groups
     *
     * @return array{labels: list<string>, series: list<array{label: string, data: list<?float>}>}
     */
    public static function pivot(array $groups): array
    {
        $days = [];
        foreach ($groups as $byDay) {
            foreach (array_keys($byDay) as $d) {
                $days[(string) $d] = true;
            }
        }
        $labels = array_map('strval', array_keys($days));
        sort($labels);

        $series = [];
        foreach ($groups as $name => $byDay) {
            $series[] = ['label' => (string) $name, 'data' => self::align($byDay, $labels)];
        }

        return ['labels' => $labels, 'series' => $series];
    }
}
