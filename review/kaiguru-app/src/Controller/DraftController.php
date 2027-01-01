<?php

declare(strict_types=1);

namespace App\Controller;

use App\Draft\DraftRepository;
use App\Draft\DraftReview;
use App\Draft\FieldComparison;
use App\Task\N8nTrigger;
use App\Task\TaskPrerequisites;
use App\Task\TaskRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

final class DraftController extends AbstractController
{
    public function __construct(
        private readonly DraftRepository $drafts,
        private readonly DraftReview $review,
        private readonly FieldComparison $fields,
        private readonly TaskRepository $tasks,
        private readonly TenantContext $tenants,
        private readonly N8nTrigger $trigger,
        private readonly TaskPrerequisites $prerequisites,
    ) {
    }

    #[Route('/tasks/{id<\d+>}/drafts/{draftId<\d+>}/approve', name: 'draft_approve', methods: ['POST'])]
    public function approve(int $id, int $draftId, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $main = !$this->draft($tenant, $id, $draftId)['platform'];
        // Approving or rejecting the main draft starts an agent, social drafts do not.
        if ($main && $this->isBlocked($tenant, $id)) {
            return $this->toTask($id, $tenant);
        }
        if ($this->review->approve($tenant, $id, $draftId)) {
            $this->addFlash('success', 'Entwurf freigegeben.');
            if ($main && !$this->trigger->isConfigured()) {
                $this->addFlash('warning', 'Es startet kein Agent: Der n8n-Webhook ist hier nicht eingerichtet.');
            }
        } else {
            $this->addFlash('warning', 'Dieser Entwurf ist nicht mehr offen, es wurde nichts geändert.');
        }

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/drafts/{draftId<\d+>}/reject', name: 'draft_reject', methods: ['POST'])]
    public function reject(int $id, int $draftId, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $main = !$this->draft($tenant, $id, $draftId)['platform'];
        $reason = trim($request->request->getString('rejection_reason'));
        if ('' === $reason) {
            $this->addFlash('error', 'Bitte einen Ablehnungsgrund angeben.');
        } elseif ($main && $this->isBlocked($tenant, $id)) {
            return $this->toTask($id, $tenant);
        } elseif ($this->review->reject($tenant, $id, $draftId, $reason)) {
            $this->addFlash('success', 'Entwurf abgelehnt.');
            if ($main && !$this->trigger->isConfigured()) {
                $this->addFlash('warning', 'Es startet kein Agent: Der n8n-Webhook ist hier nicht eingerichtet.');
            }
        } else {
            $this->addFlash('warning', 'Dieser Entwurf ist nicht mehr offen, es wurde nichts geändert.');
        }

        return $this->toTask($id, $tenant);
    }

    #[Route('/tasks/{id<\d+>}/drafts/{draftId<\d+>}/fields/{fieldKey}', name: 'draft_field', methods: ['POST'])]
    public function saveField(int $id, int $draftId, string $fieldKey, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $draft = $this->draft($tenant, $id, $draftId);
        $task = $this->tasks->find($tenant, $id);
        \assert(null !== $task);

        $rows = array_filter($this->fields->forTask($tenant, $task, $draft), static fn (array $row): bool => $row['field_key'] === $fieldKey);
        $row = reset($rows);
        if (false === $row) {
            throw $this->createNotFoundException('Feld nicht gefunden.');
        }
        if (!$row['editable']) {
            throw new AccessDeniedHttpException('Dieses Feld lässt sich hier nicht bearbeiten.');
        }
        // A form that lost its field must not silently empty the draft.
        if (!$request->request->has('value')) {
            throw new BadRequestHttpException('Wert fehlt.');
        }

        $this->drafts->updateField($tenant, $draftId, (string) $row['store_as'], $fieldKey, FieldComparison::parse($row, $request->request->getString('value')));
        $this->addFlash('success', \sprintf('„%s“ gespeichert.', $row['label']));

        return $this->redirect($this->generateUrl('task_detail', ['id' => $id, 'tenant' => $tenant]).'#fields', Response::HTTP_SEE_OTHER);
    }

    #[Route('/tasks/{id<\d+>}/drafts/{draftId<\d+>}/edit', name: 'draft_edit', methods: ['GET'])]
    public function edit(int $id, int $draftId): Response
    {
        // Bearbeitungsseite: für Nur-Lesen nicht erreichbar.
        $this->denyAccessUnlessGranted('ROLE_MAIN_USER');

        $tenant = $this->tenants->active();
        $draft = $this->draft($tenant, $id, $draftId);
        if (!$draft['platform']) {
            return $this->redirect($this->generateUrl('task_detail', ['id' => $id, 'tenant' => $tenant]).'#fields', Response::HTTP_SEE_OTHER);
        }

        return $this->render('draft/edit.html.twig', ['draft' => $draft, 'task_id' => $id]);
    }

    #[Route('/tasks/{id<\d+>}/drafts/{draftId<\d+>}/save', name: 'draft_save', methods: ['POST'])]
    public function save(int $id, int $draftId, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->draft($tenant, $id, $draftId);
        $input = $request->request;
        if (!$input->has('meta_title') || !$input->has('body')) {
            throw new BadRequestHttpException('Werte fehlen.');
        }

        $this->drafts->updateSocial($tenant, $draftId, $input->getString('meta_title') ?: null, $input->getString('body') ?: null);
        $this->addFlash('success', 'Gespeichert.');

        return $this->toTask($id, $tenant);
    }

    private function isBlocked(string $tenant, int $taskId): bool
    {
        $task = $this->tasks->find($tenant, $taskId);
        $missing = null === $task ? [] : $this->prerequisites->missing($tenant, $task);
        if ([] !== $missing) {
            $this->addFlash('error', 'Es wurde nichts geändert. '.implode(' ', $missing));
        }

        return [] !== $missing;
    }

    /**
     * @return array<string, mixed>
     */
    private function draft(string $tenant, int $taskId, int $draftId): array
    {
        return $this->drafts->find($tenant, $taskId, $draftId) ?? throw $this->createNotFoundException('Entwurf nicht gefunden.');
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
