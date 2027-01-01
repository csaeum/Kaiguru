<?php

declare(strict_types=1);

namespace App\Controller;

use App\Task\Agent5Client;
use App\Task\Agent5Failure;
use App\Task\InvalidStatusTransition;
use App\Task\N8nTrigger;
use App\Task\TaskLifecycle;
use App\Task\TaskPrerequisites;
use App\Task\TaskRepository;
use App\Task\TaskStatus;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

final class TaskActionController extends AbstractController
{
    public function __construct(
        private readonly TaskLifecycle $lifecycle,
        private readonly TaskRepository $tasks,
        private readonly TenantContext $tenants,
        private readonly N8nTrigger $trigger,
        private readonly Agent5Client $agent5,
        private readonly TaskPrerequisites $prerequisites,
    ) {
    }

    #[Route('/tasks/{id<\d+>}/status', name: 'task_status', methods: ['POST'])]
    public function status(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $status = $request->request->getString('new_status');
        if (!isset(TaskStatus::LABELS[$status])) {
            throw new BadRequestHttpException('Unbekannter Status.');
        }

        $tenant = $this->tenants->active();
        $task = \in_array($status, TaskStatus::TRIGGERS, true) ? $this->tasks->find($tenant, $id) : null;
        $missing = null === $task ? [] : $this->prerequisites->missing($tenant, $task);
        if ([] !== $missing) {
            $this->addFlash('error', 'Es wurde nichts gestartet. '.implode(' ', $missing));

            return $this->toTask($id, $tenant);
        }

        try {
            $changed = $this->lifecycle->changeStatus($tenant, $id, $status);
        } catch (InvalidStatusTransition $e) {
            $this->addFlash('error', $e->getMessage());

            return $this->toTask($id, $tenant);
        }
        if (!$changed) {
            $this->addFlash('warning', 'Die Aufgabe liegt im Papierkorb oder existiert nicht mehr.');
        } elseif (\in_array($status, TaskStatus::TRIGGERS, true) && !$this->trigger->isConfigured()) {
            $this->addFlash('warning', 'Status geändert, aber es startet kein Agent: Der n8n-Webhook ist hier nicht eingerichtet.');
        }

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/reset', name: 'task_reset', methods: ['POST'])]
    public function reset(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->lifecycle->reset($tenant, $id);

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/auto-advance', name: 'task_auto_advance', methods: ['POST'])]
    public function autoAdvance(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->lifecycle->setAutoAdvance($tenant, $id, $request->request->getBoolean('value'));

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/target-keyword', name: 'task_target_keyword', methods: ['POST'])]
    public function targetKeyword(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->lifecycle->setTargetKeyword($tenant, $id, trim($request->request->getString('target_keyword')) ?: null);

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/target-erlebniswelt', name: 'task_target_erlebniswelt', methods: ['POST'])]
    public function targetErlebniswelt(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $pageId = $request->request->getString('target_erlebniswelt');
        if ('' !== $pageId && !\in_array($pageId, array_column($this->agent5->erlebniswelten($tenant), 'id'), true)) {
            $this->addFlash('error', 'Diese Erlebniswelt ist nicht bekannt.');

            return $this->toTask($id, $tenant);
        }

        $this->lifecycle->setTargetErlebniswelt($tenant, $id, '' === $pageId ? null : $pageId);

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/discover', name: 'task_discover', methods: ['POST'])]
    public function discover(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();

        try {
            $result = $this->agent5->discover($tenant, $id);
            $this->addFlash('success', isset($result['skipped']) ? 'Felder nicht erkannt: Die Aufgabe hat keine Shopware-ID.' : \sprintf(
                'Felder erkannt: %d, davon aktiv %d und gesperrt %d.',
                (int) ($result['total'] ?? 0),
                (int) ($result['active'] ?? 0),
                (int) ($result['protected'] ?? 0),
            ));
        } catch (Agent5Failure $error) {
            $this->addFlash('error', 'Felder konnten nicht erkannt werden. '.$error->getMessage());
        }

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/backups/{backupId<\d+>}/restore', name: 'backup_restore', methods: ['POST'])]
    public function restoreBackup(int $id, int $backupId, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        if (!$this->tasks->hasOpenBackup($tenant, $id, $backupId)) {
            throw $this->createNotFoundException('Backup nicht gefunden oder schon zurückgeschrieben.');
        }

        try {
            $this->agent5->restore($tenant, $backupId);
            $this->addFlash('success', 'Wiederherstellung gestartet. Fehler erscheinen bei den Agent-Fehlern dieser Aufgabe.');
        } catch (Agent5Failure $error) {
            $this->addFlash('error', 'Wiederherstellung nicht gestartet. '.$error->getMessage());
        }

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/delete', name: 'task_delete', methods: ['POST'])]
    public function delete(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->lifecycle->moveToTrash($tenant, $id);

        return $this->redirectToRoute('board', ['tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }

    #[Route('/trash', name: 'trash', methods: ['GET'])]
    public function trash(): Response
    {
        return $this->render('task/trash.html.twig', [
            'items' => $this->tasks->trash($this->tenants->active()),
            'today' => (new \DateTimeImmutable('today'))->format('Y-m-d'),
        ]);
    }

    #[Route('/trash/{id<\d+>}/restore', name: 'trash_restore', methods: ['POST'])]
    public function restore(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->lifecycle->restore($tenant, $id);

        return $this->redirectToRoute('trash', ['tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }

    #[Route('/trash/{id<\d+>}/delete', name: 'trash_delete', methods: ['POST'])]
    public function purge(int $id, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->lifecycle->deleteFromTrash($tenant, $id);

        return $this->redirectToRoute('trash', ['tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }

    private function checkToken(Request $request): void
    {
        if (!$this->isCsrfTokenValid('task-action', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }

    private function toTask(int $id, string $tenant): Response
    {
        return $this->redirectToRoute('task_detail', ['id' => $id, 'tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }
}
