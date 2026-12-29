<?php

declare(strict_types=1);

namespace App\Controller;

use App\Settings\PromptReferenceFiles;
use App\Settings\PromptRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Prompt-Texte der Agenten bearbeiten. Ab Projekt-Admin.
 */
final class PromptTextController extends AbstractController
{
    private const CATEGORY_ORDER = ['projekt', 'product_page', 'category', 'glossary', 'blog', 'sulu_blog', 'sulu_page', 'market_derive', 'social'];
    private const CATEGORY_LABELS = [
        'projekt' => 'Projekt-Prompt (Hauptprompt)',
        'product_page' => 'Produktseite',
        'category' => 'Kategorieseite',
        'glossary' => 'Glossarseite',
        'blog' => 'Blog',
        'sulu_blog' => 'Sulu-Blog',
        'sulu_page' => 'Sulu-Seite',
        'market_derive' => 'Markt-Ableitung (AT/CH aus DE)',
        'social' => 'Social-Media-Varianten',
    ];

    public function __construct(
        private readonly PromptRepository $prompts,
        private readonly PromptReferenceFiles $files,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/settings/prompts', name: 'settings_prompts', methods: ['GET'])]
    public function index(): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $all = $this->prompts->all($this->tenants->active());

        $groups = [];
        foreach (self::CATEGORY_ORDER as $category) {
            $entries = array_values(array_filter($all, static fn (array $p): bool => ($p['category'] ?? '') === $category));
            if ([] !== $entries) {
                $groups[] = ['label' => self::CATEGORY_LABELS[$category], 'entries' => $entries];
            }
        }
        $rest = array_values(array_filter($all, static fn (array $p): bool => !\in_array($p['category'] ?? '', self::CATEGORY_ORDER, true)));
        if ([] !== $rest) {
            $groups[] = ['label' => 'Sonstige', 'entries' => $rest];
        }

        return $this->render('settings/prompts.html.twig', [
            'groups' => $groups,
            'resettable' => array_keys(PromptReferenceFiles::FILES),
        ]);
    }

    #[Route('/settings/prompts', name: 'settings_prompt_save', methods: ['POST'])]
    public function save(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $key = $request->request->getString('prompt_key');
        $body = $request->request->getString('body');

        if ('' === trim($body)) {
            $this->addFlash('warning', 'Ein leerer Prompt wird nicht gespeichert. Zum Zurückholen den Knopf „Von Datei zurücksetzen“ nutzen.');
        } elseif (!$this->prompts->update($tenant, $key, $body)) {
            throw $this->createNotFoundException('Prompt nicht gefunden.');
        } else {
            $this->addFlash('success', \sprintf('Prompt %s gespeichert.', $key));
        }

        return $this->redirectToRoute('settings_prompts', ['tenant' => $tenant, '_fragment' => 'prompt-'.$key], Response::HTTP_SEE_OTHER);
    }

    #[Route('/settings/prompts/{key<[a-z0-9_]+>}/reset', name: 'settings_prompt_reset', methods: ['POST'])]
    public function reset(string $key, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $tenant = $this->tenants->active();

        $content = $this->files->read($key);
        if (null === $content || '' === trim($content)) {
            throw $this->createNotFoundException(\sprintf('Keine Referenzdatei für %s gefunden.', $key));
        }
        if (!$this->prompts->update($tenant, $key, $content)) {
            throw $this->createNotFoundException('Prompt nicht gefunden.');
        }
        $this->addFlash('success', \sprintf('Prompt %s von der Datei zurückgesetzt.', $key));

        return $this->redirectToRoute('settings_prompts', ['tenant' => $tenant, '_fragment' => 'prompt-'.$key], Response::HTTP_SEE_OTHER);
    }

    private function checkToken(Request $request): void
    {
        if (!$this->isCsrfTokenValid('prompt-text', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }
}
