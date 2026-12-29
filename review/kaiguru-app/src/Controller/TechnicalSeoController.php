<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\LineChartFactory;
use App\Chart\Period;
use App\Chart\TechnicalSeoRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;
use Symfony\UX\Chartjs\Model\Chart;

/**
 * Technisches SEO: verwaiste Seiten, kaputte externe Links und Filter-URLs aus dem Sitecrawl.
 */
final class TechnicalSeoController extends AbstractController
{
    public function __construct(
        private readonly TechnicalSeoRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/technisches-seo', name: 'technical_seo', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $selected = $request->query->getString('sales_channel', '');
        if ('' !== $selected && !\in_array($selected, $this->markets->channels($tenant), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $channel = '' === $selected ? null : $selected;
        $period = Period::fromRequest($request, 90);

        return $this->render('chart/technical_seo.html.twig', [
            'channel' => $selected,
            'channels' => $this->markets->channels($tenant),
            'period' => $period,
            'limit' => TechnicalSeoRepository::LIST_LIMIT,
            'orphans' => $this->repository->orphanCounts($tenant, $channel),
            'orphan_pages' => $this->repository->orphanPages($tenant, $channel),
            'orphan_chart' => $this->chart($this->repository->orphanHistory($tenant, $channel, $period), 'Seiten'),
            'broken' => $this->repository->brokenLinkCounts($tenant, $channel),
            'broken_links' => $this->repository->brokenLinks($tenant, $channel),
            'broken_chart' => $this->chart($this->repository->brokenLinkHistory($tenant, $channel, $period), 'Links'),
            'filter' => $this->repository->filterUrls($tenant, $channel),
            'filter_chart' => $this->chart($this->repository->filterUrlHistory($tenant, $channel, $period), 'URLs'),
        ]);
    }

    /**
     * @param array<string, array<string, float>> $groups
     */
    private function chart(array $groups, string $title): ?Chart
    {
        if ([] === $groups) {
            return null;
        }
        $pivot = LineChartFactory::pivot($groups);

        return $this->charts->create($pivot['labels'], $pivot['series'], $title);
    }
}
