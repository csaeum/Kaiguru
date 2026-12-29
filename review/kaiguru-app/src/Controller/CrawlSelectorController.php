<?php

declare(strict_types=1);

namespace App\Controller;

use App\Settings\CrawlSelectorRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Crawl-Selektoren bearbeiten. Ab Projekt-Admin.
 */
final class CrawlSelectorController extends AbstractController
{
    private const MAX_SELECTOR_LENGTH = 500;

    public function __construct(
        private readonly CrawlSelectorRepository $selectors,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/settings/crawl-selectors', name: 'settings_crawl_selectors', methods: ['GET'])]
    public function index(): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');

        return $this->render('settings/crawl_selectors.html.twig', [
            'selectors' => $this->selectors->all($this->tenants->active()),
            'known_types' => ['shopware_product', 'shopware_category', 'shopware_glossary', 'shopware_blog', 'sulu_page', 'sulu_blog'],
        ]);
    }

    #[Route('/settings/crawl-selectors', name: 'settings_crawl_selector_save', methods: ['POST'])]
    public function save(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $contentType = trim($request->request->getString('content_type'));
        $selector = trim($request->request->getString('container_selector'));

        if (1 !== preg_match('/^[a-z0-9_]+$/', $contentType) || '' === $selector || mb_strlen($selector) > self::MAX_SELECTOR_LENGTH) {
            throw new BadRequestHttpException('Inhaltstyp (Kleinbuchstaben, Ziffern, Unterstrich) und CSS-Selektor sind Pflicht.');
        }
        $tenant = $this->tenants->active();
        $this->selectors->save($tenant, $contentType, $selector, trim($request->request->getString('label')));
        $this->addFlash('success', \sprintf('Selektor für %s gespeichert.', $contentType));

        return $this->redirectToRoute('settings_crawl_selectors', ['tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }

    #[Route('/settings/crawl-selectors/{contentType<[a-z0-9_]+>}/delete', name: 'settings_crawl_selector_delete', methods: ['POST'])]
    public function delete(string $contentType, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        if (!$this->selectors->delete($tenant, $contentType)) {
            throw $this->createNotFoundException('Selektor nicht gefunden.');
        }
        $this->addFlash('warning', \sprintf('Selektor für %s entfernt. Agent 1 nutzt dafür jetzt den globalen Fallback main.content-main.', $contentType));

        return $this->redirectToRoute('settings_crawl_selectors', ['tenant' => $tenant], Response::HTTP_SEE_OTHER);
    }

    private function checkToken(Request $request): void
    {
        if (!$this->isCsrfTokenValid('crawl-selector', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }
}
