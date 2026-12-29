<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\Period;
use App\Chart\SummaryRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;
use Symfony\UX\Chartjs\Builder\ChartBuilderInterface;
use Symfony\UX\Chartjs\Model\Chart;

/**
 * Übersicht (Kennzahlen im gewählten Zeitraum mit Verlauf, wahlweise je Markt).
 */
final class SummaryController extends AbstractController
{
    public function __construct(
        private readonly SummaryRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly ChartBuilderInterface $charts,
    ) {
    }

    #[Route('/uebersicht', name: 'summary', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', '');
        if ('' !== $channel && !\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $market = '' === $channel ? null : $channel;
        $period = Period::fromRequest($request, 90);
        $scope = null === $market ? 'Summe aller Märkte' : 'Markt '.$market;
        $visibility = $this->repository->visibility($tenant, $market, $period);
        $clicks = $this->repository->clicks($tenant, $market, $period);
        $conversions = $this->repository->conversions($tenant, $market, $period);
        $paid = $this->repository->paid($tenant, $market, $period);
        $pipeline = $this->repository->pipeline($tenant, $market);

        $tiles = [
            [
                'title' => 'Sichtbarkeitsindex (geschätzt)',
                'hint' => $scope.', aktueller Wert. Basiert auf den Suchvolumen-Schätzwerten von DataForSEO, keine echte Messung.',
                'metrics' => [['label' => null, 'value' => [] === $visibility ? null : end($visibility), 'unit' => '', 'chart' => $this->sparkline($visibility, '#f59e0b')]],
            ],
            [
                'title' => 'Content-Pipeline',
                'hint' => 'Aktueller Bestand ohne Papierkorb, keine Historie.'.(null === $market ? '' : ' Nur Aufgaben des Marktes '.$market.'.'),
                'metrics' => [
                    ['label' => 'offen', 'value' => $pipeline['open'], 'unit' => '', 'chart' => null],
                    ['label' => 'veröffentlicht', 'value' => $pipeline['published'], 'unit' => '', 'chart' => null],
                ],
            ],
            [
                'title' => 'GSC-Klicks',
                'hint' => $scope.'. Aufschlüsselung je URL: Kanal-Korrelation.',
                'metrics' => [['label' => null, 'value' => array_sum($clicks), 'unit' => '', 'chart' => $this->sparkline($clicks, '#2563eb')]],
            ],
            [
                'title' => 'Conversions',
                'hint' => $scope.', alle Goals inklusive Ecommerce.',
                'metrics' => [['label' => null, 'value' => array_sum($conversions), 'unit' => '', 'chart' => $this->sparkline($conversions, '#16a34a')]],
            ],
            [
                'title' => 'Paid: Kosten und Conversions',
                'hint' => 'Google Ads, '.$scope.'.',
                'metrics' => [
                    ['label' => 'Kosten', 'value' => array_sum($paid['cost']), 'unit' => ' €', 'chart' => $this->sparkline($paid['cost'], '#dc2626')],
                    ['label' => 'Conversions', 'value' => array_sum($paid['conversions']), 'unit' => '', 'chart' => $this->sparkline($paid['conversions'], '#16a34a')],
                ],
            ],
        ];

        return $this->render('chart/summary.html.twig', [
            'tiles' => $tiles,
            'period' => $period,
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
        ]);
    }

    /**
     * Kleiner Verlauf ohne Achsen. Leere Reihe: keine Grafik.
     *
     * @param array<string, float> $series
     */
    private function sparkline(array $series, string $color): ?Chart
    {
        if ([] === $series) {
            return null;
        }

        $chart = $this->charts->createChart(Chart::TYPE_LINE);
        $chart->setData([
            'labels' => array_keys($series),
            'datasets' => [['data' => array_values($series), 'borderColor' => $color, 'backgroundColor' => $color.'22', 'fill' => true]],
        ]);
        $chart->setOptions([
            'maintainAspectRatio' => false,
            'animation' => false,
            'interaction' => ['mode' => 'index', 'intersect' => false],
            'plugins' => ['legend' => ['display' => false]],
            'elements' => ['point' => ['radius' => 0, 'hoverRadius' => 3], 'line' => ['borderWidth' => 2, 'tension' => 0.2]],
            'scales' => ['x' => ['display' => false], 'y' => ['display' => false, 'beginAtZero' => true]],
        ]);

        return $chart;
    }
}
