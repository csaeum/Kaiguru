<?php

declare(strict_types=1);

namespace App\Controller;

use App\Draft\DraftRepository;
use App\Draft\FieldComparison;
use App\Gsc\GscRepository;
use App\Security\KaiguruUser;
use App\Task\Agent5Client;
use App\Task\CmsType;
use App\Task\NewTask;
use App\Task\TaskCreator;
use App\Task\TaskPrerequisites;
use App\Task\TaskRepository;
use App\Task\TaskStatus;
use App\Tenant\Market;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\Routing\Attribute\Route;

final class TaskController extends AbstractController
{
    public function __construct(
        private readonly DraftRepository $drafts,
        private readonly FieldComparison $fieldComparison,
        private readonly GscRepository $gsc,
        private readonly TaskRepository $tasks,
        private readonly TaskCreator $taskCreator,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly Agent5Client $agent5,
        private readonly TaskPrerequisites $prerequisites,
    ) {
    }

    #[Route('/board', name: 'board', methods: ['GET'])]
    public function board(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $filter = $this->filter($request);

        return $this->render('task/board.html.twig', [
            'columns' => TaskStatus::board($this->tasks->forBoard($tenant, $filter['locale'], $filter['cms_type'], $filter['priority'])),
            'filter' => $filter,
            'locales' => $this->markets->locales($this->tenants->active()),
            'cms_types' => CmsType::LABELS,
            'status_labels' => TaskStatus::LABELS,
        ]);
    }

    #[Route('/published', name: 'published', methods: ['GET'])]
    public function published(Request $request): Response
    {
        $filter = $this->filter($request);

        return $this->render('task/published.html.twig', [
            'items' => $this->tasks->published($this->tenants->active(), $filter['locale'], $filter['cms_type']),
            'filter' => $filter,
            'locales' => $this->markets->locales($this->tenants->active()),
            'cms_types' => CmsType::LABELS,
        ]);
    }

    #[Route('/tasks/new', name: 'task_new', methods: ['GET'])]
    public function new(): Response
    {
        // Formularseite zum Anlegen: für Nur-Lesen nicht erreichbar.
        $this->denyAccessUnlessGranted('ROLE_MAIN_USER');

        return $this->render('task/new.html.twig', [
            'locales' => $this->markets->locales($this->tenants->active()),
            'cms_types' => CmsType::LABELS,
            'task_types' => NewTask::TASK_TYPES,
        ]);
    }

    #[Route('/tasks/new', name: 'task_create', methods: ['POST'])]
    public function create(Request $request): Response
    {
        if (!$this->isCsrfTokenValid('task-new', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }

        $tenant = $this->tenants->active();
        $error = NewTask::formError($request->request, $this->markets->locales($tenant));
        if (null !== $error) {
            $this->addFlash('error', $error);

            return $this->redirectToRoute('task_new', ['tenant' => $tenant], Response::HTTP_SEE_OTHER);
        }

        $user = $this->getUser();
        \assert($user instanceof KaiguruUser);
        $taskId = $this->taskCreator->create($tenant, NewTask::fromForm($request->request, $user->email ?? $user->name, $request->request->getBoolean('auto_advance')));
        $this->addFlash('success', \sprintf('Aufgabe %d angelegt.', $taskId));

        return $this->redirectToRoute('task_detail', ['id' => $taskId, 'tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }

    #[Route('/tasks/{id<\d+>}', name: 'task_detail', methods: ['GET'])]
    public function detail(int $id): Response
    {
        $tenant = $this->tenants->active();
        $task = $this->tasks->find($tenant, $id);
        if (null === $task) {
            throw $this->createNotFoundException('Aufgabe nicht gefunden.');
        }

        $mainDraft = $this->drafts->main($tenant, $id);
        $fields = $this->fieldComparison->forTask($tenant, $task, $mainDraft);
        $url = null === $task['url'] ? null : (string) $task['url'];
        $shopwareEntity = null !== $task['cms_id'] && !$task['deleted_at'] && \in_array($task['cms_type'], ['shopware_product', 'shopware_category', 'shopware_blog'], true);
        $switchable = $shopwareEntity && 'shopware_blog' !== $task['cms_type'] && \in_array($task['status'], ['open', 'briefing', 'researching'], true);

        return $this->render('task/detail.html.twig', [
            'task' => $task,
            'main_draft' => $mainDraft,
            'social_drafts' => $this->drafts->socials($tenant, $id),
            // A protected or inactive H1 maps to the native name and is never filled.
            'fields' => array_values(array_filter($fields, static fn (array $row): bool => 'h1' !== $row['field_key'] || (!$row['protected'] && $row['active']))),
            'show_h1' => [] === array_filter($fields, static fn (array $row): bool => 'h1' === $row['field_key'] && ($row['protected'] || !$row['active'])),
            'briefing' => $this->decoded($task['briefing_data']),
            'research' => $this->decoded($task['seo_research_data']),
            'backups' => $this->tasks->backups($tenant, $id),
            'optimizations' => null === $url ? [] : $this->gsc->optimizations($tenant, $url),
            'channel' => Market::CHANNELS[$task['locale']] ?? 'de',
            'agent5_ready' => $this->agent5->isConfigured(),
            'shopware_entity' => $shopwareEntity,
            'switchable' => $switchable,
            // Agent 5 reads the list with the shop write access and fails without it.
            'erlebniswelten' => $switchable && $this->prerequisites->hasShopAccess($tenant) ? $this->agent5->erlebniswelten($tenant) : [],
            'missing_prerequisites' => $this->prerequisites->missing($tenant, $task),
            'status_history' => $this->tasks->statusHistory($tenant, $id),
            'gsc_keywords' => null === $task['url'] ? [] : $this->gsc->topKeywords($tenant, (string) $task['url'], (string) $task['locale']),
            'opportunities' => $this->tasks->opportunities($tenant, $id),
            'agent_runs' => $this->tasks->latestRuns($tenant, $id),
            'agent_errors' => $this->tasks->errors($tenant, $id),
            'agent_labels' => TaskStatus::AGENT_LABELS,
            'step_agent' => TaskStatus::STEP_AGENTS[$task['status']] ?? null,
            'next_status' => TaskStatus::next((string) $task['status'], !empty($task['target_erlebniswelt'])),
            'previous_status' => TaskStatus::previous((string) $task['status'], !empty($task['target_erlebniswelt'])),
            'steps' => TaskStatus::steps((string) $task['status'], !empty($task['target_erlebniswelt'])),
            'can_retrigger' => \in_array($task['status'], TaskStatus::TRIGGERS, true),
            'status_labels' => TaskStatus::LABELS,
            'cms_types' => CmsType::LABELS,
            'task_types' => NewTask::TASK_TYPES,
        ]);
    }

    /**
     * @return array<mixed>
     */
    private function decoded(mixed $json): array
    {
        $value = \is_string($json) ? json_decode($json, true, 512, \JSON_THROW_ON_ERROR) : null;

        return \is_array($value) ? $value : [];
    }

    /**
     * @return array{locale: ?string, cms_type: ?string, priority: ?string}
     */
    private function filter(Request $request): array
    {
        $value = static function (string $name) use ($request): ?string {
            $value = $request->query->getString($name);

            return '' === $value ? null : $value;
        };

        return ['locale' => $value('locale'), 'cms_type' => $value('cms_type'), 'priority' => $value('priority')];
    }
}
