<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\LineChartFactory;
use App\Chart\Period;
use App\Chart\SearchConsoleAiRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Search Console, KI-Daten von Google (scope=generativeAi, Issue #215): Klicks und Impressionen der KI-Funktionen
 * neben den Web-Zahlen je Markt, dazu die Seiten mit den meisten KI-Impressionen. Es gibt keine Position und keine
 * Suchanfragen. Die KI-Zahlen sind nach unserer Messung ein Teil der Web-Zahlen und werden nie addiert.
 */
final class SearchConsoleAiController extends AbstractController
{
    public function __construct(
        private readonly SearchConsoleAiRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/search-console/ki', name: 'search_console_ai', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        $period = Period::fromRequest($request, 90);
        $daily = $this->repository->daily($tenant, $channel, $period);
        $labels = array_column($daily, 'd');

        // The share only counts days that have AI rows, otherwise a long period would dilute it with days before the data starts.
        $ai = ['clicks' => 0.0, 'impressions' => 0.0];
        $web = ['clicks' => 0.0, 'impressions' => 0.0];
        $hasData = false;
        foreach ($daily as $day) {
            if (null === $day['ai_impressions']) {
                continue;
            }
            $hasData = true;
            $ai['clicks'] += $day['ai_clicks'] ?? 0.0;
            $ai['impressions'] += $day['ai_impressions'];
            $web['clicks'] += $day['web_clicks'] ?? 0.0;
            $web['impressions'] += $day['web_impressions'] ?? 0.0;
        }

        return $this->render('chart/search_console_ai.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'period' => $period,
            'has_data' => $hasData,
            'totals' => [
                'impressions' => $ai['impressions'],
                'clicks' => $ai['clicks'],
                'ctr' => $ai['impressions'] > 0 ? $ai['clicks'] / $ai['impressions'] : null,
                'share' => $web['impressions'] > 0 ? $ai['impressions'] / $web['impressions'] : null,
            ],
            'impressions' => $this->charts->create($labels, [
                ['label' => 'Web-Impressionen', 'data' => array_column($daily, 'web_impressions'), 'color' => '#94a3b8'],
                ['label' => 'KI-Impressionen', 'data' => array_column($daily, 'ai_impressions'), 'color' => '#7c3aed', 'axis' => 'y1'],
            ], 'Web-Impressionen', 'KI-Impressionen'),
            'clicks' => $this->charts->create($labels, [
                ['label' => 'Web-Klicks', 'data' => array_column($daily, 'web_clicks'), 'color' => '#2563eb'],
                ['label' => 'KI-Klicks', 'data' => array_column($daily, 'ai_clicks'), 'color' => '#7c3aed', 'axis' => 'y1'],
            ], 'Web-Klicks', 'KI-Klicks'),
            'pages' => $this->repository->topPages($tenant, $channel, $period),
        ]);
    }
}
