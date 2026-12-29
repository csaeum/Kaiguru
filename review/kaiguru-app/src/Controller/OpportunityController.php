<?php

declare(strict_types=1);

namespace App\Controller;

use App\Gsc\GscRepository;
use App\Opportunity\OpportunityGroup;
use App\Opportunity\OpportunityRepository;
use App\Opportunity\OpportunityType;
use App\Pagination\Pager;
use App\Security\KaiguruUser;
use App\Task\CmsType;
use App\Task\NewTask;
use App\Task\OpportunityAlreadyTaken;
use App\Task\TaskCreator;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\Routing\Attribute\Route;

final class OpportunityController extends AbstractController
{
    private const PAGE_SIZE = 50;

    public function __construct(
        private readonly OpportunityRepository $opportunities,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly GscRepository $gsc,
        private readonly TaskCreator $taskCreator,
    ) {
    }

    #[Route('/opportunities', name: 'opportunities', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $type = $this->optional($request, 'type');
        $locale = $this->optional($request, 'locale');
        $status = $this->optional($request, 'status') ?? 'new';
        $grouped = 'new' === $status;
        $group = OpportunityGroup::normalize($this->optional($request, 'gruppe'));
        // A type outside the tab would silently show an empty list.
        if (null !== $type && !\in_array($type, OpportunityGroup::types($group), true)) {
            $type = null;
        }
        // Non-"new" lists are flat and span all tabs, the tab only splits the open work.
        $tabGroup = $grouped ? $group : null;

        $total = $grouped
            ? $this->opportunities->countGrouped($tenant, $type, $locale, $tabGroup)
            : $this->opportunities->count($tenant, $type, $locale, $status);
        $pager = new Pager($total, self::PAGE_SIZE, $request->query->getInt('page', 1));

        return $this->render('opportunity/index.html.twig', [
            'items' => $grouped
                ? $this->opportunities->listGrouped($tenant, $type, $locale, self::PAGE_SIZE, $pager->offset, $tabGroup)
                : $this->opportunities->list($tenant, $type, $locale, $status, self::PAGE_SIZE, $pager->offset),
            'pager' => $pager,
            'grouped' => $grouped,
            'multi_locale_paths' => $grouped ? [] : $this->opportunities->multiLocalePaths($tenant),
            'types' => $grouped ? OpportunityGroup::types($group) : array_keys(OpportunityType::LABELS),
            'group' => $group,
            'groups' => OpportunityGroup::LABELS,
            'group_counts' => $this->opportunities->countsByGroup($tenant),
            'can_create_task' => OpportunityGroup::canCreateTask($group),
            'cms_types' => CmsType::LABELS,
            'locales' => $this->markets->locales($this->tenants->active()),
            'today' => (new \DateTimeImmutable('today'))->format('Y-m-d'),
            'filter' => ['type' => $type, 'locale' => $locale, 'status' => $status],
            'query' => array_filter(['tenant' => $tenant, 'gruppe' => $group, 'type' => $type, 'locale' => $locale, 'status' => $status]),
        ]);
    }

    #[Route('/opportunities/{id<\d+>}', name: 'opportunity_detail', methods: ['GET'])]
    public function detail(int $id, Request $request): Response
    {
        $tenant = $this->tenants->active();
        $tab = OpportunityGroup::normalize($this->optional($request, 'gruppe'));
        $group = $this->opportunities->group($tenant, $id, $tab);
        if (null === $group) {
            return $this->gone($tenant);
        }

        return $this->render('opportunity/detail.html.twig', [
            'tab' => $tab,
            'can_create_task' => OpportunityGroup::canCreateTask($tab),
            'opp' => $group,
            'gsc_keywords' => $this->gsc->topKeywords($tenant, $group['url'], $group['locale']),
            'optimizations' => $this->gsc->optimizations($tenant, $group['url']),
            'today' => (new \DateTimeImmutable('today'))->format('Y-m-d'),
            'cms_types' => CmsType::LABELS,
            'locales' => $this->markets->locales($this->tenants->active()),
        ]);
    }

    #[Route('/opportunities/{id<\d+>}/accept', name: 'opportunity_accept', methods: ['POST'])]
    public function accept(int $id, Request $request): Response
    {
        if (!$this->isCsrfTokenValid('opportunity-accept', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }

        $tenant = $this->tenants->active();
        $tab = OpportunityGroup::normalize($request->request->getString('gruppe'));
        if (!OpportunityGroup::canCreateTask($tab)) {
            throw new AccessDeniedHttpException('Aus technischen Fehlern wird keine Textaufgabe angelegt.');
        }
        // The group comes from the database, not from the form, so a stale page cannot widen it.
        // It only holds the findings of this tab, so the other tabs' findings stay open.
        $group = $this->opportunities->group($tenant, $id, $tab);
        if (null === $group || null !== $group['active_task_id']) {
            return $this->gone($tenant);
        }

        $input = $request->request;
        $error = NewTask::formError($input, $this->markets->locales($tenant));
        if (null === $error && '' === trim($input->getString('url')) && \in_array('competitor_keyword_gap', $group['opportunity_types'], true)) {
            $error = 'Bitte die eigene Ziel-URL angeben.';
        }
        if (null !== $error) {
            $this->addFlash('error', $error);

            return $this->redirectToRoute('opportunity_detail', ['id' => $id, 'tenant' => $tenant, 'gruppe' => $tab], Response::HTTP_SEE_OTHER);
        }

        $user = $this->getUser();
        \assert($user instanceof KaiguruUser);

        try {
            $taskId = $this->taskCreator->createFromOpportunityGroup($tenant, $group, NewTask::fromForm($input, $user->email ?? $user->name, true));
        } catch (OpportunityAlreadyTaken) {
            return $this->gone($tenant);
        }

        $this->addFlash('success', \sprintf('Aufgabe %d angelegt.', $taskId));

        return $this->redirectToRoute('task_detail', ['id' => $taskId, 'tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }

    #[Route('/opportunities/{id<\d+>}/ignore', name: 'opportunity_ignore', methods: ['POST'])]
    public function ignore(int $id, Request $request): Response
    {
        if (!$this->isCsrfTokenValid('opportunity-ignore', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }

        $ids = array_values(array_filter(array_map(intval(...), explode(',', $request->request->getString('opp_ids')))));
        $tenant = $this->tenants->active();
        $this->opportunities->ignore($tenant, [] === $ids ? [$id] : $ids);

        // Stay on the same page and filter, otherwise working through a list restarts at page 1.
        $back = array_filter([
            'tenant' => $tenant,
            'gruppe' => $this->optional($request, 'gruppe'),
            'type' => $this->optional($request, 'type'),
            'locale' => $this->optional($request, 'locale'),
            'status' => $this->optional($request, 'status'),
            'page' => $this->optional($request, 'page'),
        ]);

        return $this->redirectToRoute('opportunities', $back, Response::HTTP_SEE_OTHER);
    }

    private function gone(string $tenant): Response
    {
        $this->addFlash('warning', 'Diese Opportunity ist nicht mehr offen. Unter „Alle“ ist sie weiter zu finden.');

        return $this->redirectToRoute('opportunities', ['tenant' => $tenant, 'status' => 'all'], Response::HTTP_SEE_OTHER);
    }

    private function optional(Request $request, string $name): ?string
    {
        $value = $request->query->getString($name);

        return '' === $value ? null : $value;
    }
}
