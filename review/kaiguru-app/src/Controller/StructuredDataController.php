<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\CrawlExportRepository;
use App\Chart\StructuredDataRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Strukturierte Daten (JSON-LD, Microdata, RDFa) je Seitentyp aus dem Screaming-Frog-Crawl:
 * Abdeckung, vorhandene Schema.org-Typen und Seiten mit Validierungsproblemen oder ganz ohne Daten.
 */
final class StructuredDataController extends AbstractController
{
    public function __construct(
        private readonly StructuredDataRepository $repository,
        private readonly CrawlExportRepository $crawlExport,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/structured-data', name: 'structured_data', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        return $this->render('chart/structured_data.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'coverage' => $this->repository->coverage($tenant, $channel),
            'usage' => $this->repository->typeUsage($tenant, $channel),
            'invalid' => $this->repository->problems($tenant, $channel, false),
            'missing' => $this->repository->problems($tenant, $channel, true),
            'top_issues' => $this->crawlExport->topIssues($tenant, $channel),
        ]);
    }
}
