<?php

declare(strict_types=1);

namespace App\Controller;

use App\Settings\MarketProfileRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Markt-Profile bearbeiten (Hinweis und Glossar je Locale). Ab Projekt-Admin.
 */
final class MarketProfileController extends AbstractController
{
    public function __construct(
        private readonly MarketProfileRepository $profiles,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/settings/markets', name: 'settings_markets', methods: ['GET'])]
    public function index(): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');

        return $this->render('settings/markets.html.twig', ['profiles' => $this->profiles->all($this->tenants->active())]);
    }

    #[Route('/settings/markets', name: 'settings_market_save', methods: ['POST'])]
    public function save(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        if (!$this->isCsrfTokenValid('market-profile', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
        $tenant = $this->tenants->active();
        $locale = $request->request->getString('locale');

        $saved = $this->profiles->update(
            $tenant,
            $locale,
            $request->request->getString('extra_prompt'),
            MarketProfileRepository::parseGlossary($request->request->getString('glossary')),
        );
        if (!$saved) {
            throw $this->createNotFoundException('Markt-Profil nicht gefunden.');
        }
        $this->addFlash('success', \sprintf('Markt-Profil %s gespeichert.', $locale));

        return $this->redirectToRoute('settings_markets', ['tenant' => $tenant, '_fragment' => 'market-'.$locale], Response::HTTP_SEE_OTHER);
    }
}
