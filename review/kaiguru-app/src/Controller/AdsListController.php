<?php

declare(strict_types=1);

namespace App\Controller;

use App\Ads\AdsListRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Google Ads als Listen: alle Kampagnen, alle Keywords und die Paid/Organik-Gegenüberstellung.
 * Ergänzt die Diagramm-Seite „Google Ads“. Lesbar für jede Stufe.
 */
final class AdsListController extends AbstractController
{
    /** Neben den Märkten des Mandanten „all“ für Kampagnen ohne eindeutige Ausrichtung. */
    private const ALL = 'all';

    public function __construct(
        private readonly AdsListRepository $ads,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/google-ads/kampagnen', name: 'ads_campaigns', methods: ['GET'])]
    public function campaigns(Request $request): Response
    {
        [$days, $market] = $this->filters($request);

        return $this->render('ads/campaigns.html.twig', $this->view($days, $market) + [
            'campaigns' => $this->ads->campaigns($this->tenants->active(), $days, $market),
        ]);
    }

    #[Route('/google-ads/keywords', name: 'ads_keywords', methods: ['GET'])]
    public function keywords(Request $request): Response
    {
        [$days, $market] = $this->filters($request);

        return $this->render('ads/keywords.html.twig', $this->view($days, $market) + [
            'keywords' => $this->ads->keywords($this->tenants->active(), $days, $market),
            'limit' => AdsListRepository::KEYWORD_LIMIT,
            'signal_labels' => AdsListRepository::SIGNAL_LABELS,
        ]);
    }

    #[Route('/google-ads/overlap', name: 'ads_overlap', methods: ['GET'])]
    public function overlap(Request $request): Response
    {
        [, $market] = $this->filters($request);

        return $this->render('ads/overlap.html.twig', $this->view(30, $market) + [
            'rows' => $this->ads->overlap($this->tenants->active(), $market),
            'signal_labels' => AdsListRepository::SIGNAL_LABELS,
        ]);
    }

    /**
     * @return array{0: int, 1: ?string}
     */
    private function filters(Request $request): array
    {
        $days = $request->query->getInt('days', 30);
        if (!\in_array($days, AdsListRepository::PERIODS, true)) {
            throw new BadRequestHttpException('Unbekannter Zeitraum.');
        }
        $market = $request->query->getString('market');
        if ('' !== $market && !\in_array($market, $this->marketChoices(), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        return [$days, '' === $market ? null : $market];
    }

    /**
     * @return array{days: int, market: ?string, periods: list<int>, markets: list<string>}
     */
    private function view(int $days, ?string $market): array
    {
        return ['days' => $days, 'market' => $market, 'periods' => AdsListRepository::PERIODS, 'markets' => $this->marketChoices()];
    }

    /**
     * Märkte des Mandanten, für die Ads Kampagnen führen kann (nicht „international“), plus „all“.
     *
     * @return list<string>
     */
    private function marketChoices(): array
    {
        $own = array_values(array_filter(
            $this->markets->channels($this->tenants->active()),
            static fn (string $c): bool => 'international' !== $c,
        ));

        return [...$own, self::ALL];
    }
}
