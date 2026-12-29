<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\DataForSeoChartRepository;
use App\Chart\LineChartFactory;
use App\Chart\Period;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * DataForSEO: Sichtbarkeit, Keyword-Rankings, Konkurrenz, Keyword-Lücken und Backlinks.
 */
final class DataForSeoController extends AbstractController
{
    /** Backlinks werden nur monatlich erhoben, ein kurzes Fenster hätte kaum Punkte. */
    private const BACKLINK_DAYS = 730;

    public function __construct(
        private readonly DataForSeoChartRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/dataforseo', name: 'dataforseo', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $band = $request->query->getString('gap_band', 'top10');
        if (!isset(DataForSeoChartRepository::GAP_BANDS[$band])) {
            throw new BadRequestHttpException('Unbekannte Schwelle.');
        }

        $period = Period::fromRequest($request, 180);
        $backlinkPeriod = Period::lastDays(self::BACKLINK_DAYS);
        $visibility = $this->repository->visibility($tenant, $channel, $period);
        $gaps = $this->repository->gaps($tenant, $channel, $band, $period);
        $referring = LineChartFactory::pivot($this->repository->backlinks($tenant, 'referring_domains', $backlinkPeriod));
        $total = LineChartFactory::pivot($this->repository->backlinks($tenant, 'backlinks', $backlinkPeriod));
        $flow = LineChartFactory::pivot($this->repository->backlinkFlow($tenant, $backlinkPeriod));

        return $this->render('chart/dataforseo.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'band' => $band,
            'bands' => array_keys(DataForSeoChartRepository::GAP_BANDS),
            'period' => $period,
            'visibility' => [] === $visibility ? null : $this->charts->create(array_column($visibility, 'd'), [
                ['label' => 'Sichtbarkeitsindex (geschätzt)', 'data' => array_column($visibility, 'index'), 'color' => '#f59e0b'],
                ['label' => 'DataForSEO-ETV (geschätzt)', 'data' => array_column($visibility, 'etv'), 'color' => '#2563eb'],
            ], 'Wert'),
            'movement' => $this->repository->movement($tenant, $channel),
            'rankings' => $this->repository->rankings($tenant, $channel),
            'competitors' => $this->repository->competitorKeywords($tenant, $channel),
            'gaps' => [] === $gaps ? null : $this->charts->create(array_keys($gaps), [
                ['label' => 'Lücken-Keywords', 'data' => array_values($gaps), 'color' => '#7c3aed'],
            ], 'Anzahl Keywords'),
            'referring' => [] === $referring['series'] ? null : $this->charts->create($referring['labels'], $referring['series'], 'Verweisende Domains'),
            'backlinks' => [] === $total['series'] ? null : $this->charts->create($total['labels'], $total['series'], 'Backlinks'),
            'flow' => [] === $flow['series'] ? null : $this->charts->create($flow['labels'], $flow['series'], 'Domains pro Monat'),
        ]);
    }
}
