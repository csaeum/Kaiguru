<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\ContentHierarchyAnalyzer;
use App\Chart\ContentPositionRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Content-Hierarchie: wo auf der gerenderten Seite liegen H1, erster Absatz, Preis, Kaufen-Knopf,
 * FAQ und Produktliste? Monatliche Messung per Screaming Frog an einer festen Stichprobe, Desktop
 * und Mobil getrennt. Zeigt Verteilung je Seitentyp, Ausreißer und fehlende Elemente.
 */
final class ContentHierarchyController extends AbstractController
{
    private const VIEWPORTS = ['desktop' => 'Desktop', 'mobile' => 'Mobil'];

    public function __construct(
        private readonly ContentPositionRepository $repository,
        private readonly ContentHierarchyAnalyzer $analyzer,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/content-hierarchy', name: 'content_hierarchy', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $viewport = $request->query->getString('viewport', 'desktop');
        if (!isset(self::VIEWPORTS[$viewport])) {
            throw new BadRequestHttpException('Unbekannter Viewport.');
        }

        $latest = $this->repository->latest($tenant, $channel, $viewport);

        return $this->render('chart/content_hierarchy.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'viewport' => $viewport,
            'viewports' => self::VIEWPORTS,
            'measured_on' => $latest['measured_on'],
            'result' => $this->analyzer->analyze($latest['rows']),
            'typical_from' => ContentHierarchyAnalyzer::TYPICAL_FROM,
            'typical_to' => ContentHierarchyAnalyzer::TYPICAL_TO,
        ]);
    }
}
