<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\ContentClusterRepository;
use App\Chart\Period;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Content-Cluster: je Suchanfrage die konkurrierenden URLs mit Seitentyp, Klicktiefe und Position.
 * Zeigt, ob eine Kategorieseite für den Begriff im Wettbewerb ist oder nur Produkte ranken.
 */
final class ContentClusterController extends AbstractController
{
    public function __construct(
        private readonly ContentClusterRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/content-cluster', name: 'content_cluster', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $period = Period::fromRequest($request, 30);

        return $this->render('chart/content_cluster.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'period' => $period,
            'clusters' => $this->repository->clusters($tenant, $channel, $period),
        ]);
    }
}
