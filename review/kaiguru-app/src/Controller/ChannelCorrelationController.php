<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\ChannelChartRepository;
use App\Chart\Period;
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
 * Kanal-Korrelation (GSC × Matomo × Optimierungen): Zeitreihe je Markt plus Tabelle je URL.
 * Gezeichnet mit Chart.js.
 */
final class ChannelCorrelationController extends AbstractController
{
    public function __construct(
        private readonly ChannelChartRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly ChartBuilderInterface $charts,
    ) {
    }

    #[Route('/kanal-korrelation', name: 'channel_correlation', methods: ['GET'])]
    public function channel(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $period = Period::fromRequest($request, 90);
        $search = trim($request->query->getString('q'));

        $start = hrtime(true);
        $series = $this->repository->series($tenant, $channel, $period);
        $urls = $this->repository->urlTable($tenant, $channel, $search);
        $queryMs = (hrtime(true) - $start) / 1_000_000;

        $labels = array_keys($series['clicks'] + $series['visits'] + $series['visibility']);
        sort($labels);
        $line = static fn (array $values): array => array_map(static fn (string $d): ?float => $values[$d] ?? null, $labels);

        $chart = $this->charts->createChart(Chart::TYPE_LINE);
        $chart->setData([
            'labels' => $labels,
            'datasets' => [
                ['label' => 'GSC-Klicks', 'data' => $line($series['clicks']), 'borderColor' => '#2563eb', 'backgroundColor' => '#2563eb', 'yAxisID' => 'y'],
                ['label' => 'Matomo-Besuche', 'data' => $line($series['visits']), 'borderColor' => '#16a34a', 'backgroundColor' => '#16a34a', 'yAxisID' => 'y'],
                ['label' => 'Sichtbarkeitsindex', 'data' => $line($series['visibility']), 'borderColor' => '#f59e0b', 'backgroundColor' => '#f59e0b', 'yAxisID' => 'y1', 'pointRadius' => 4, 'pointHoverRadius' => 6],
            ],
        ]);
        $chart->setOptions([
            'maintainAspectRatio' => false,
            'animation' => false,
            'spanGaps' => true,
            'interaction' => ['mode' => 'index', 'intersect' => false],
            'elements' => ['point' => ['radius' => 0, 'hoverRadius' => 4], 'line' => ['borderWidth' => 2]],
            'scales' => [
                'y' => ['position' => 'left', 'beginAtZero' => true, 'title' => ['display' => true, 'text' => 'Klicks / Besuche']],
                'y1' => ['position' => 'right', 'beginAtZero' => true, 'grid' => ['drawOnChartArea' => false], 'title' => ['display' => true, 'text' => 'Sichtbarkeitsindex']],
            ],
        ]);

        return $this->render('chart/channel_correlation.html.twig', [
            'chart' => $chart,
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'period' => $period,
            'query_ms' => $queryMs,
            'points' => \count($labels),
            'urls' => $urls,
            'search' => $search,
        ]);
    }
}
