<?php

declare(strict_types=1);

namespace App\Controller;

use App\Competitor\CompetitorRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Konkurrenten übernehmen oder verwerfen. Ab Projekt-Admin, weil ein übernommener Konkurrent
 * jede Woche bezahlte DataForSEO-Abrufe auslöst.
 */
final class CompetitorController extends AbstractController
{
    public function __construct(
        private readonly CompetitorRepository $competitors,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/competitors', name: 'competitors', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $tenant = $this->tenants->active();
        $status = $request->query->getString('status', 'candidate');
        if (!\in_array($status, CompetitorRepository::STATUSES, true)) {
            throw new BadRequestHttpException('Unbekannter Status.');
        }
        $channel = $this->channel($request->query->getString('sales_channel'));

        return $this->render('competitor/index.html.twig', [
            'items' => $this->competitors->list($tenant, $status, $channel),
            'counts' => $this->competitors->counts($tenant, $channel),
            'status' => $status,
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'max_limit' => CompetitorRepository::MAX_KEYWORD_LIMIT,
            'default_limit' => CompetitorRepository::DEFAULT_KEYWORD_LIMIT,
        ]);
    }

    #[Route('/competitors/{id<\d+>}/status', name: 'competitor_status', methods: ['POST'])]
    public function status(int $id, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        if (!$this->isCsrfTokenValid('competitor', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
        $tenant = $this->tenants->active();
        $status = $request->request->getString('status');
        if (!\in_array($status, CompetitorRepository::STATUSES, true)) {
            throw new BadRequestHttpException('Unbekannter Status.');
        }
        if (!$this->competitors->setStatus($tenant, $id, $status)) {
            throw $this->createNotFoundException('Konkurrent nicht gefunden.');
        }
        $this->addFlash('success', match ($status) {
            'confirmed' => 'Als Konkurrent übernommen, wird ab dem nächsten Sonntag abgefragt.',
            'rejected' => 'Verworfen, wird nicht mehr abgefragt und nicht wieder vorgeschlagen.',
            default => 'Zurück zu den Kandidaten gelegt.',
        });

        // Back to the list the button was on.
        return $this->redirectToRoute('competitors', [
            'tenant' => $tenant,
            'status' => $this->listStatus($request->request->getString('back_status')),
            'sales_channel' => $this->channel($request->request->getString('back_channel')),
        ], Response::HTTP_SEE_OTHER);
    }

    #[Route('/competitors/{id<\d+>}/limit', name: 'competitor_limit', methods: ['POST'])]
    public function limit(int $id, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->assertToken($request);
        $tenant = $this->tenants->active();
        $limit = filter_var($request->request->getString('keyword_limit'), \FILTER_VALIDATE_INT);

        try {
            if (false === $limit) {
                throw new \InvalidArgumentException('Das Limit muss eine ganze Zahl sein.');
            }
            if (!$this->competitors->setLimit($tenant, $id, $limit)) {
                throw $this->createNotFoundException('Konkurrent nicht gefunden oder nicht übernommen.');
            }
            $this->addFlash('success', 'Limit gespeichert, es gilt ab dem nächsten Sonntag.');
        } catch (\InvalidArgumentException $exception) {
            $this->addFlash('error', $exception->getMessage().' Nichts gespeichert.');
        }

        return $this->backToList($tenant, $request);
    }

    #[Route('/competitors/{id<\d+>}/delete', name: 'competitor_delete', methods: ['POST'])]
    public function delete(int $id, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->assertToken($request);
        $tenant = $this->tenants->active();
        if (!$this->competitors->delete($tenant, $id)) {
            throw $this->createNotFoundException('Konkurrent nicht gefunden.');
        }
        $this->addFlash('success', 'Gelöscht. Die Konkurrenzerkennung kann die Domain später wieder als Kandidat vorschlagen.');

        return $this->backToList($tenant, $request);
    }

    #[Route('/competitors/new', name: 'competitor_create', methods: ['POST'])]
    public function create(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->assertToken($request);
        $tenant = $this->tenants->active();
        $known = $this->markets->channels($tenant);
        $channels = array_values(array_filter(
            $request->request->all('sales_channel'),
            static fn (mixed $c): bool => \is_string($c) && \in_array($c, $known, true),
        ));
        $limit = filter_var($request->request->getString('keyword_limit'), \FILTER_VALIDATE_INT);

        try {
            if (false === $limit) {
                throw new \InvalidArgumentException('Das Limit muss eine ganze Zahl sein.');
            }
            $this->competitors->add($tenant, $channels, $request->request->getString('competitor'), $request->request->getString('base_url'), $limit);
            $this->addFlash('success', 'Konkurrent angelegt, er wird ab dem nächsten Sonntag abgefragt.');
        } catch (\InvalidArgumentException $exception) {
            $this->addFlash('error', $exception->getMessage().' Nichts gespeichert.');
        }

        return $this->redirectToRoute('competitors', ['tenant' => $tenant, 'status' => 'confirmed'], Response::HTTP_SEE_OTHER);
    }

    private function assertToken(Request $request): void
    {
        if (!$this->isCsrfTokenValid('competitor', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }

    private function backToList(string $tenant, Request $request): Response
    {
        return $this->redirectToRoute('competitors', [
            'tenant' => $tenant,
            'status' => $this->listStatus($request->request->getString('back_status')),
            'sales_channel' => $this->channel($request->request->getString('back_channel')),
        ], Response::HTTP_SEE_OTHER);
    }

    private function channel(string $value): ?string
    {
        if ('' === $value) {
            return null;
        }
        if (!\in_array($value, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        return $value;
    }

    private function listStatus(string $value): string
    {
        return \in_array($value, CompetitorRepository::STATUSES, true) ? $value : 'candidate';
    }
}
