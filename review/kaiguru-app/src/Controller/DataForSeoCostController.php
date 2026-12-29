<?php

declare(strict_types=1);

namespace App\Controller;

use App\DataForSeo\CostRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Kosten der DataForSEO-Abfragen je Tag und Abfrage-Typ. Nur für den Hauptadmin, die Kosten stehen nicht in den lesenden DataForSEO-Seiten.
 */
final class DataForSeoCostController extends AbstractController
{
    public function __construct(
        private readonly CostRepository $costs,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/dataforseo/kosten', name: 'dataforseo_costs', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_ADMIN');
        $days = $request->query->getInt('days', 30);
        if (!\in_array($days, CostRepository::PERIODS, true)) {
            throw new BadRequestHttpException('Unbekannter Zeitraum.');
        }

        $byDay = $this->costs->byDay($this->tenants->active(), $days);

        return $this->render('dataforseo/costs.html.twig', [
            'days' => $days,
            'periods' => CostRepository::PERIODS,
            'by_day' => $byDay,
            'total_usd' => array_sum(array_column($byDay, 'usd')),
            'total_eur' => array_sum(array_column($byDay, 'eur')),
        ]);
    }
}
