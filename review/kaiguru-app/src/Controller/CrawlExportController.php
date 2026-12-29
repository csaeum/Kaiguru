<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\CrawlExportCsv;
use App\Chart\CrawlExportRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\HeaderUtils;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Crawl-Export: Stand des letzten Sitecrawls je Markt und die Ergebnisse als CSV zum Download. Lesbar für jede
 * Stufe (Analyse-Seite, nur GET). Die Daten ändern sich erst mit dem nächsten Crawl, der wirklich funktioniert hat.
 * Ein fehlgeschlagener Lauf lässt den alten Stand stehen und wird auf der Seite benannt.
 */
final class CrawlExportController extends AbstractController
{
    /** Klartext zum Status des letzten Versuchs (Spalte site_crawl_runs.last_status). */
    private const STATUS_TEXT = [
        'timeout' => 'Der Spider wurde nach der Höchstdauer abgebrochen.',
        'error' => 'Der Spider-Lauf ist fehlgeschlagen.',
        'no_export' => 'Der Spider hat keinen Export geliefert.',
        'licence' => 'Die Spider-Lizenz fehlt in der Umgebung des Crawls.',
        'no_sitemap' => 'Die Sitemap des Shops war nicht ladbar (Wartungsmodus?).',
    ];

    public function __construct(
        private readonly CrawlExportRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/crawl-export', name: 'crawl_export', methods: ['GET'])]
    public function index(): Response
    {
        $tenant = $this->tenants->active();
        $runs = $this->repository->runs($tenant);
        $counts = $this->repository->counts($tenant);

        $markets = [];
        foreach ($this->markets->channels($this->tenants->active()) as $channel) {
            $run = $runs[$channel] ?? null;
            $markets[] = [
                'channel' => $channel,
                'run' => $run,
                'counts' => $counts[$channel] ?? ['pages' => 0, 'pages_with_errors' => 0, 'pages_with_warnings' => 0, 'broken_links' => 0],
                'failed' => null !== $run && 'ok' !== $run['last_status'],
                'status_text' => null !== $run ? (self::STATUS_TEXT[$run['last_status']] ?? 'Der Spider-Lauf war nicht erfolgreich.') : null,
            ];
        }

        $kinds = [];
        foreach (CrawlExportRepository::kinds() as $kind) {
            $kinds[$kind] = CrawlExportRepository::describe($kind);
        }

        return $this->render('chart/crawl_export.html.twig', ['markets' => $markets, 'kinds' => $kinds]);
    }

    #[Route('/crawl-export/{sales_channel}/{kind}.csv', name: 'crawl_export_download', requirements: ['sales_channel' => '[a-z]+', 'kind' => '[a-z-]+'], methods: ['GET'])]
    public function download(string $sales_channel, string $kind): Response
    {
        if (!\in_array($sales_channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $description = CrawlExportRepository::describe($kind);
        if (null === $description) {
            throw new BadRequestHttpException('Unbekannte Download-Art.');
        }

        $tenant = $this->tenants->active();
        // Date of the data, not of the download: the file only changes with the next working crawl.
        $success = $this->repository->runs($tenant)[$sales_channel]['last_success_at'] ?? null;
        $date = null !== $success ? substr($success, 0, 10) : date('Y-m-d');

        $response = new StreamedResponse(function () use ($tenant, $sales_channel, $kind, $description): void {
            CrawlExportCsv::write(
                fopen('php://output', 'wb') ?: throw new \RuntimeException('Ausgabe nicht beschreibbar.'),
                $description['header'],
                $this->repository->rows($tenant, $sales_channel, $kind),
            );
        });
        $response->headers->set('Content-Type', 'text/csv; charset=UTF-8');
        $response->headers->set('Content-Disposition', HeaderUtils::makeDisposition(
            HeaderUtils::DISPOSITION_ATTACHMENT,
            \sprintf('kaiguru-%s-%s-%s-%s.csv', $tenant, $sales_channel, $kind, $date),
        ));
        // Large files are written row by row, the reverse proxy must not collect them first.
        $response->headers->set('X-Accel-Buffering', 'no');

        return $response;
    }
}
