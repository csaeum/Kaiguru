<?php

declare(strict_types=1);

namespace App\Controller;

use App\Settings\DataForSeoDomainRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Einstellungen für die DataForSEO-Abfragen: Limits und Schalter je eigener Domain. Nur für den Hauptadmin.
 */
final class DataForSeoSettingsController extends AbstractController
{
    public function __construct(
        private readonly DataForSeoDomainRepository $domains,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/settings/dataforseo', name: 'settings_dataforseo', methods: ['GET'])]
    public function index(): Response
    {
        $this->denyAccessUnlessGranted('ROLE_ADMIN');

        return $this->render('settings/dataforseo.html.twig', [
            'domains' => $this->domains->all($this->tenants->active()),
            'max_limit' => DataForSeoDomainRepository::MAX_LIMIT,
        ]);
    }

    #[Route('/settings/dataforseo/domains/{channel}', name: 'settings_dataforseo_save', requirements: ['channel' => '[a-z]{2,20}'], methods: ['POST'])]
    public function save(string $channel, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_ADMIN');
        if (!$this->isCsrfTokenValid('dataforseo-domain', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
        $tenant = $this->tenants->active();

        $limits = [];
        foreach (['keyword_limit', 'ai_keyword_limit', 'keyword_ideas_limit'] as $field) {
            $value = filter_var($request->request->getString($field), \FILTER_VALIDATE_INT);
            if (false === $value) {
                $this->addFlash('error', 'Ein Limit muss eine ganze Zahl sein. Nichts gespeichert.');

                return $this->back($tenant, $channel);
            }
            $limits[] = $value;
        }

        try {
            $saved = $this->domains->update($tenant, $channel, $limits[0], $limits[1], $limits[2], $request->request->has('active'));
        } catch (\InvalidArgumentException $exception) {
            $this->addFlash('error', $exception->getMessage().' Nichts gespeichert.');

            return $this->back($tenant, $channel);
        }
        if (!$saved) {
            throw $this->createNotFoundException('Markt nicht gefunden.');
        }
        $this->addFlash('success', \sprintf('Markt %s gespeichert, die Werte gelten ab dem nächsten Lauf.', $channel));

        return $this->back($tenant, $channel);
    }

    private function back(string $tenant, string $channel): Response
    {
        return $this->redirectToRoute('settings_dataforseo', ['tenant' => $tenant, '_fragment' => 'domain-'.$channel], Response::HTTP_SEE_OTHER);
    }
}
