<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\ImpactRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Wirkung: Durchlaufzeit, Vorher/Nachher der Optimierungen und lange nicht bearbeitete Seiten.
 */
final class ImpactController extends AbstractController
{
    public function __construct(
        private readonly ImpactRepository $repository,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/wirkung', name: 'impact', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $window = $request->query->getInt('window', ImpactRepository::WINDOWS[0]);
        if (!\in_array($window, ImpactRepository::WINDOWS, true)) {
            throw new BadRequestHttpException('Unbekanntes Vergleichsfenster.');
        }
        $tenant = $this->tenants->active();

        return $this->render('chart/impact.html.twig', [
            'window' => $window,
            'windows' => ImpactRepository::WINDOWS,
            'average_days' => $this->repository->averageDays($tenant),
            'best' => $this->repository->best($tenant, $window),
            'ineffective' => $this->repository->ineffective($tenant, $window),
            'latest' => $this->repository->latest($tenant, $window),
            'stale' => $this->repository->stalePages($tenant),
        ]);
    }
}
