<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\PipelineHealthRepository;
use App\Status\CronSchedule;
use App\Status\WorkflowStatus;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Pipeline-Gesundheit: letzter Lauf je Cronjob und Agent-Fehler der letzten Tage.
 * Die Alarm-Mails dazu verschickt n8n.
 */
final class PipelineHealthController extends AbstractController
{
    public const WINDOWS = [7 => '7 Tage', 30 => '30 Tage', 60 => '60 Tage'];

    public function __construct(
        private readonly PipelineHealthRepository $repository,
        private readonly TenantContext $tenants,
        private readonly WorkflowStatus $workflows,
    ) {
    }

    #[Route('/pipeline-gesundheit', name: 'pipeline_health', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_ADMIN');
        $window = $request->query->getInt('window', 7);
        if (!isset(self::WINDOWS[$window])) {
            throw new BadRequestHttpException('Unbekannter Zeitraum.');
        }

        $tenant = $this->tenants->active();
        $now = new \DateTimeImmutable('now', new \DateTimeZone('UTC'));
        $jobs = array_map(static fn (array $j): array => $j + ['next' => CronSchedule::next($j['schedule'], $now)], $this->repository->jobs());

        return $this->render('chart/pipeline_health.html.twig', [
            'window' => $window,
            'windows' => self::WINDOWS,
            'jobs' => $jobs,
            'n8n_runs' => $this->workflows->n8n(),
            'dify_runs' => $this->workflows->dify(),
            'now' => $now,
            'broken' => \count(array_filter($jobs, static fn (array $j): bool => \in_array($j['status'], ['error', 'unknown'], true))),
            'by_agent' => $this->repository->errorsByAgent($tenant, $window),
            'errors' => $this->repository->recentErrors($tenant, $window),
        ]);
    }
}
