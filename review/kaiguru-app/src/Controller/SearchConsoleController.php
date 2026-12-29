<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\LineChartFactory;
use App\Chart\Period;
use App\Chart\SearchConsoleChartRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Search Console (Google) und Bing Webmaster Tools: Klicks, Impressionen, CTR und Position je Markt plus die Top-Suchanfragen (Bing zusätzlich Top-Seiten und Crawl-Statistik).
 */
final class SearchConsoleController extends AbstractController
{
    public function __construct(
        private readonly SearchConsoleChartRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/search-console', name: 'search_console', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        $source = $request->query->getString('source', 'google');
        if (!\in_array($source, ['google', 'bing'], true)) {
            throw new BadRequestHttpException('Unbekannte Quelle.');
        }

        $period = Period::fromRequest($request, 90);
        $bing = 'bing' === $source;
        $daily = $bing ? $this->repository->bingDaily($tenant, $channel, $period) : $this->repository->daily($tenant, $channel, $period);
        $labels = array_column($daily, 'd');
        $crawl = $bing ? $this->repository->bingCrawl($tenant, $channel, $period) : [];

        return $this->render('chart/search_console.html.twig', [
            'channel' => $channel,
            'source' => $source,
            'channels' => $this->markets->channels($this->tenants->active()),
            'period' => $period,
            'has_data' => [] !== $daily,
            'volume' => $this->charts->create($labels, [
                ['label' => 'Klicks', 'data' => array_column($daily, 'clicks'), 'color' => '#2563eb'],
                ['label' => 'Impressionen', 'data' => array_column($daily, 'impressions'), 'color' => '#94a3b8', 'axis' => 'y1'],
            ], 'Klicks', 'Impressionen'),
            'quality' => $this->charts->create($labels, [
                ['label' => 'CTR', 'data' => array_map(static fn (float $v): float => round($v * 100, 2), array_column($daily, 'ctr')), 'color' => '#16a34a'],
                ['label' => 'Ø Position', 'data' => array_map(static fn (float $v): float => round($v, 1), array_column($daily, 'position')), 'color' => '#f59e0b', 'axis' => 'y1'],
            ], 'CTR in %', 'Position (1 = oben)', true),
            'queries' => $bing ? $this->repository->bingTopQueries($tenant, $channel, $period) : $this->repository->topQueries($tenant, $channel, $period),
            'pages' => $bing ? $this->repository->bingTopPages($tenant, $channel, $period) : [],
            'crawl' => [] === $crawl ? null : $this->charts->create(array_column($crawl, 'd'), [
                ['label' => 'Gecrawlte Seiten', 'data' => array_column($crawl, 'crawled'), 'color' => '#2563eb'],
                ['label' => 'Crawl-Fehler', 'data' => array_column($crawl, 'errors'), 'color' => '#dc2626'],
                ['label' => 'Im Index', 'data' => array_column($crawl, 'indexed'), 'color' => '#16a34a', 'axis' => 'y1'],
            ], 'Seiten pro Tag', 'Im Index'),
        ]);
    }
}
