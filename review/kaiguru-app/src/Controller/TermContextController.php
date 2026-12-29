<?php

declare(strict_types=1);

namespace App\Controller;

use App\Settings\TermContextRepository;
use App\Settings\WikidataClient;
use App\Tenant\TenantContext;
use App\Url\HttpUrl;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;
use Symfony\Contracts\HttpClient\Exception\ExceptionInterface;

/**
 * Begriffs-Kontext pflegen und Begriffe mit Wikidata verknüpfen. Ab Projekt-Admin.
 * Eine Wikidata-Zuordnung entsteht nie aus der Trefferliste, sondern erst nach dem Bestätigungsschritt.
 */
final class TermContextController extends AbstractController
{
    private const CSRF = 'term-context';

    public function __construct(
        private readonly TermContextRepository $terms,
        private readonly WikidataClient $wikidata,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/settings/term-context', name: 'settings_terms', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');

        $searchTerm = trim($request->query->getString('wikidata_term'));
        $searchQuery = trim($request->query->getString('wikidata_query'));
        $results = [];
        $error = null;
        if ('' !== $searchTerm && '' !== $searchQuery) {
            try {
                $results = $this->wikidata->search($searchQuery);
            } catch (ExceptionInterface) {
                $error = 'Wikidata ist gerade nicht erreichbar. Bitte später noch einmal versuchen.';
            }
        }

        return $this->render('settings/terms.html.twig', [
            'terms' => $this->terms->all($this->tenants->active()),
            'locales' => TermContextRepository::LOCALES,
            'search_term' => $searchTerm,
            'search_query' => $searchQuery,
            'search_results' => $results,
            'search_error' => $error,
        ]);
    }

    #[Route('/settings/term-context', name: 'settings_term_save', methods: ['POST'])]
    public function save(Request $request): Response
    {
        $this->guard($request);
        $term = trim($request->request->getString('term'));
        $context = trim($request->request->getString('context'));
        $sourceUrl = trim($request->request->getString('source_url'));
        if ('' === $term || '' === $context || mb_strlen($term) > 200) {
            throw new BadRequestHttpException('Begriff und Kontext sind Pflicht.');
        }
        $this->assertHttpUrl($sourceUrl);

        $synonyms = array_values(array_unique(array_filter(
            array_map('trim', preg_split('/\R/', $request->request->getString('synonyms')) ?: []),
            static fn (string $s): bool => '' !== $s,
        )));
        $this->terms->save(
            $this->tenants->active(),
            $term,
            $context,
            trim($request->request->getString('facts')),
            $sourceUrl,
            trim($request->request->getString('source_label')),
            $synonyms,
        );

        return $this->done(\sprintf('Begriff %s gespeichert.', $term), $term);
    }

    #[Route('/settings/term-context/glossary-urls', name: 'settings_term_glossary', methods: ['POST'])]
    public function glossary(Request $request): Response
    {
        $this->guard($request);
        $term = $request->request->getString('term');
        $urls = [];
        foreach (TermContextRepository::LOCALES as $locale) {
            $url = trim($request->request->getString('url_'.str_replace('-', '_', $locale)));
            $this->assertHttpUrl($url);
            $urls[$locale] = $url;
        }
        if (!$this->terms->setGlossaryUrls($this->tenants->active(), $term, $urls)) {
            throw $this->createNotFoundException('Begriff nicht gefunden.');
        }

        return $this->done(\sprintf('Glossar-URLs für %s gespeichert.', $term), $term);
    }

    #[Route('/settings/term-context/delete', name: 'settings_term_delete', methods: ['POST'])]
    public function delete(Request $request): Response
    {
        $this->guard($request);
        $term = $request->request->getString('term');
        if (!$this->terms->delete($this->tenants->active(), $term)) {
            throw $this->createNotFoundException('Begriff nicht gefunden.');
        }

        return $this->done(\sprintf('Begriff %s entfernt.', $term), null);
    }

    #[Route('/settings/term-context/wikidata-confirm', name: 'settings_term_wikidata_confirm', methods: ['GET'])]
    public function confirm(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $term = trim($request->query->getString('term'));
        $qid = trim($request->query->getString('qid'));
        if ('' === $term || !WikidataClient::isQid($qid)) {
            throw new BadRequestHttpException('Begriff und eine gültige Q-ID sind erforderlich.');
        }

        try {
            $entity = $this->wikidata->entity($qid);
        } catch (ExceptionInterface) {
            $entity = null;
        }
        $summary = null !== $entity ? $this->wikidata->summary($entity['wikipedia_url']) : null;

        return $this->render('settings/term_confirm.html.twig', ['term' => $term, 'qid' => $qid, 'entity' => $entity, 'summary' => $summary]);
    }

    #[Route('/settings/term-context/wikidata-set', name: 'settings_term_wikidata_set', methods: ['POST'])]
    public function set(Request $request): Response
    {
        $this->guard($request);
        $term = trim($request->request->getString('term'));
        $qid = trim($request->request->getString('qid'));
        if (!WikidataClient::isQid($qid)) {
            throw new BadRequestHttpException('Ungültige Q-ID.');
        }
        $wikipediaUrl = trim($request->request->getString('wikipedia_url'));
        $wikipediaUrlEn = trim($request->request->getString('wikipedia_url_en'));
        $this->assertHttpUrl($wikipediaUrl);
        $this->assertHttpUrl($wikipediaUrlEn);

        $saved = $this->terms->setWikidata(
            $this->tenants->active(),
            $term,
            $qid,
            $this->nullable($request, 'wikidata_label'),
            $this->nullable($request, 'gnd_id'),
            '' === $wikipediaUrl ? null : $wikipediaUrl,
            $this->nullable($request, 'wikipedia_summary'),
            $this->nullable($request, 'wikidata_label_en'),
            '' === $wikipediaUrlEn ? null : $wikipediaUrlEn,
        );
        if (!$saved) {
            throw $this->createNotFoundException('Begriff nicht gefunden.');
        }

        return $this->done(\sprintf('%s mit %s verknüpft.', $term, $qid), $term);
    }

    #[Route('/settings/term-context/wikidata-clear', name: 'settings_term_wikidata_clear', methods: ['POST'])]
    public function clear(Request $request): Response
    {
        $this->guard($request);
        $term = $request->request->getString('term');
        if (!$this->terms->clearWikidata($this->tenants->active(), $term)) {
            throw $this->createNotFoundException('Begriff nicht gefunden.');
        }

        return $this->done(\sprintf('Wikidata-Zuordnung von %s entfernt.', $term), $term);
    }

    private function guard(Request $request): void
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        if (!$this->isCsrfTokenValid(self::CSRF, $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }

    private function nullable(Request $request, string $key): ?string
    {
        $value = trim($request->request->getString($key));

        return '' === $value ? null : $value;
    }

    /**
     * Fremde Adressen landen später als Link in der Oberfläche, deshalb nur http(s).
     */
    private function assertHttpUrl(string $url): void
    {
        if ('' !== $url && !HttpUrl::isValid($url)) {
            throw new BadRequestHttpException('Adressen müssen mit http:// oder https:// beginnen.');
        }
    }

    private function done(string $message, ?string $term): Response
    {
        $this->addFlash('success', $message);

        return $this->redirectToRoute('settings_terms', ['tenant' => $this->tenants->active()], Response::HTTP_SEE_OTHER);
    }
}
