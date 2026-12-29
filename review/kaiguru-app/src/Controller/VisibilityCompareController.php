<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\LineChartFactory;
use App\Chart\Period;
use App\Chart\VisibilityCompareRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Sichtbarkeits-Vergleich: die eigene Domain eines Marktes gegen dessen aktive Konkurrenten, mit DataForSEO-ETV und
 * eigenem Sichtbarkeitsindex.
 */
final class VisibilityCompareController extends AbstractController
{
    public function __construct(
        private readonly VisibilityCompareRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/sichtbarkeit-vergleich', name: 'visibility_compare', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $basis = $request->query->getString('basis', 'current');
        if (!\in_array($basis, VisibilityCompareRepository::BASES, true)) {
            throw new BadRequestHttpException('Unbekannte Sichtbarkeitsbasis.');
        }
        $competitors = $this->repository->competitors($tenant, $channel);
        $competitorId = $request->query->has('competitor') ? $request->query->getInt('competitor') : (int) array_key_first($competitors);
        if ([] !== $competitors && !isset($competitors[$competitorId])) {
            throw new BadRequestHttpException('Unbekannter Konkurrent.');
        }
        $period = Period::fromRequest($request, 180);

        $etv = LineChartFactory::pivot($this->repository->etv($tenant, $channel, $period));
        $latest = $this->repository->latest($tenant, $basis, $channel);
        $scored = array_values(array_filter($latest, static fn (array $r): bool => null !== $r['score']));
        $own = $this->repository->ownSeries($tenant, $channel, $basis, $period);
        $rival = [] === $competitors ? [] : $this->repository->competitorSeries($tenant, $competitorId, $basis, $period);

        return $this->render('chart/visibility_compare.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'basis' => $basis,
            'competitors' => $competitors,
            'competitor_id' => $competitorId,
            'period' => $period,
            'etv' => [] === $etv['series'] ? null : $this->charts->create($etv['labels'], $etv['series'], 'DataForSEO-ETV'),
            'scores' => [] === $scored ? null : $this->charts->bars(array_column($scored, 'domain'), array_column($scored, 'score'), 'Score'),
            'bar_height' => max(160, 28 * \count($scored) + 60),
            'latest' => $latest,
            'own_score' => [] === $own ? null : $this->charts->create(array_column($own, 'd'), [['label' => 'Score', 'data' => array_column($own, 'score'), 'color' => '#f59e0b']], 'Score'),
            'own_keywords' => [] === $own ? null : $this->charts->create(array_column($own, 'd'), [['label' => 'Keywords', 'data' => array_column($own, 'keywords'), 'color' => '#2563eb']], 'Keyword-Anzahl'),
            'rival_score' => [] === $rival ? null : $this->charts->create(array_column($rival, 'd'), [['label' => 'Score', 'data' => array_column($rival, 'score'), 'color' => '#f59e0b']], 'Score'),
            'rival_keywords' => [] === $rival ? null : $this->charts->create(array_column($rival, 'd'), [
                ['label' => 'Keywords', 'data' => array_column($rival, 'keywords'), 'color' => '#2563eb'],
                ['label' => 'Neu hinzugekommen', 'data' => array_column($rival, 'new'), 'color' => '#16a34a', 'axis' => 'y1'],
            ], 'Keyword-Anzahl', 'Neue Keywords'),
        ]);
    }
}
