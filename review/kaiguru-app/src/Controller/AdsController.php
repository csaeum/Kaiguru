<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\AdsChartRepository;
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
 * Google Ads: Kosten, Klicks, Conversions und CPA sowie Top-Kampagnen und -Keywords.
 */
final class AdsController extends AbstractController
{
    /** Ads kennt neben den Märkten „all“ für Kampagnen ohne eindeutige Standortausrichtung. */
    private const ALL = 'all';

    public function __construct(
        private readonly AdsChartRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/google-ads', name: 'ads', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channels = $this->channels($tenant);
        $channel = $request->query->getString('sales_channel', $channels[0]);
        if (!\in_array($channel, $channels, true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        $period = Period::fromRequest($request, 90);
        $cost = LineChartFactory::pivot($this->repository->costByChannel($tenant, $period));

        $daily = $this->repository->daily($tenant, $channel, $period);
        $days = array_column($daily, 'd');

        return $this->render('chart/ads.html.twig', [
            'channel' => $channel,
            'channels' => $channels,
            'period' => $period,
            'cost' => [] === $cost['series'] ? null : $this->charts->create($cost['labels'], $cost['series'], 'Kosten in €'),
            'performance' => [] === $daily ? null : $this->charts->create($days, [
                ['label' => 'Klicks', 'data' => array_column($daily, 'clicks'), 'color' => '#2563eb'],
                ['label' => 'Conversions', 'data' => array_column($daily, 'conversions'), 'color' => '#16a34a', 'axis' => 'y1'],
            ], 'Klicks', 'Conversions'),
            'cpa' => [] === $daily ? null : $this->charts->create($days, [
                ['label' => 'CPA in €', 'data' => array_column($daily, 'cpa'), 'color' => '#dc2626'],
            ], 'Kosten pro Conversion in €'),
            'campaigns' => $this->repository->topCampaigns($tenant, $period),
            'keywords' => $this->repository->topKeywords($tenant, $period),
        ]);
    }

    /**
     * Märkte des Mandanten, für die Ads Kampagnen führen kann (nicht „international“), plus „all“.
     *
     * @return list<string>
     */
    private function channels(string $tenant): array
    {
        $own = array_values(array_filter(
            $this->markets->channels($tenant),
            static fn (string $c): bool => 'international' !== $c,
        ));

        return [...$own, self::ALL];
    }
}
