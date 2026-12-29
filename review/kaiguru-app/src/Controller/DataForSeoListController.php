<?php

declare(strict_types=1);

namespace App\Controller;

use App\DataForSeo\KeywordRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * DataForSEO als Listen: Keywords (eigene und Konkurrenz), KI-Sichtbarkeit, Lücken, Backlinks,
 * verlorene Links und Keyword-Ideen. Nur lesend, Admin wie die übrigen DataForSEO-Seiten.
 */
final class DataForSeoListController extends AbstractController
{
    public function __construct(
        private readonly KeywordRepository $repository,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/dataforseo/keywords', name: 'dataforseo_keywords', methods: ['GET'])]
    public function keywords(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $source = $this->choice($request, 'source', ['own', 'competitor'], 'own');
        $potential = 'potential' === $this->choice($request, 'basis', ['current', 'potential'], 'current');
        $sort = $this->choice($request, 'sort', ['volume', 'position'], 'volume');
        $limit = $this->limit($request, 100);

        $competitors = $this->repository->competitorChoices($tenant);
        $selected = $request->query->getString('competitor');
        if ('' === $selected && [] !== $competitors) {
            $selected = $competitors[0]['base_url'];
        }

        if ('competitor' === $source) {
            $keywords = '' === $selected ? [] : $this->repository->competitor($tenant, $selected, $potential, $sort, $limit);
            $own = $this->repository->ownSet($tenant);
            foreach ($keywords as &$k) {
                $k['also_own'] = isset($own[mb_strtolower((string) $k['keyword'])]);
            }
            unset($k);
            $counts = $ai = [];
        } else {
            $keywords = $this->repository->own($tenant, $potential, $sort, $limit);
            $counts = $potential ? [] : $this->repository->competitorCounts($tenant);
            $ai = $potential ? [] : $this->repository->aiByKeyword($tenant);
        }

        return $this->render('dataforseo/keywords.html.twig', [
            'keywords' => $keywords,
            'source' => $source,
            'potential' => $potential,
            'sort' => $sort,
            'limit' => $limit,
            'limits' => KeywordRepository::LIMITS,
            'competitors' => $competitors,
            'selected' => $selected,
            'counts' => $counts,
            'ai' => $ai,
        ]);
    }

    #[Route('/dataforseo/keywords/detail', name: 'dataforseo_keyword_detail', methods: ['GET'])]
    public function keywordDetail(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $keyword = trim($request->query->getString('keyword'));
        if ('' === $keyword) {
            throw new NotFoundHttpException('Kein Keyword angegeben.');
        }
        $ai = $this->repository->aiByKeyword($tenant);
        $hits = $this->repository->ownHits($tenant, $keyword);
        foreach ($hits as &$hit) {
            $hit['ai'] = $ai[mb_strtolower($keyword).'|'.$hit['sales_channel']] ?? null;
        }
        unset($hit);

        return $this->render('dataforseo/keyword_detail.html.twig', [
            'keyword' => $keyword,
            'own_hits' => $hits,
            'competitor_groups' => $this->repository->competitorHits($tenant, $keyword),
            'cannibalization' => $this->repository->cannibalization($tenant, $keyword),
        ]);
    }

    #[Route('/dataforseo/ki', name: 'dataforseo_ai', methods: ['GET'])]
    public function ai(): Response
    {

        return $this->render('dataforseo/ai.html.twig', ['keywords' => $this->repository->aiKeywords($this->tenants->active())]);
    }

    #[Route('/dataforseo/ki/detail', name: 'dataforseo_ai_detail', methods: ['GET'])]
    public function aiDetail(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $keyword = trim($request->query->getString('keyword'));
        $channel = trim($request->query->getString('sales_channel'));
        if ('' === $keyword || '' === $channel) {
            throw new NotFoundHttpException('Kein Keyword oder Markt angegeben.');
        }

        return $this->render('dataforseo/ai_detail.html.twig', [
            'keyword' => $keyword,
            'channel' => $channel,
            'citation' => $this->repository->aiByKeyword($tenant)[mb_strtolower($keyword).'|'.$channel] ?? null,
            'items' => $this->repository->aiItems($tenant, $keyword, $channel),
        ]);
    }

    #[Route('/dataforseo/luecken', name: 'dataforseo_gaps', methods: ['GET'])]
    public function gaps(Request $request): Response
    {
        $band = $this->choice($request, 'band', array_keys(KeywordRepository::GAP_BANDS), 'top20');
        $sort = $this->choice($request, 'sort', ['volume', 'position'], 'volume');
        $limit = $this->limit($request, 300);

        return $this->render('dataforseo/gaps.html.twig', [
            'gaps' => $this->repository->gaps($this->tenants->active(), $band, $sort, $limit),
            'band' => $band,
            'bands' => array_keys(KeywordRepository::GAP_BANDS),
            'sort' => $sort,
            'limit' => $limit,
            'limits' => KeywordRepository::LIMITS,
        ]);
    }

    #[Route('/dataforseo/backlinks', name: 'dataforseo_backlinks', methods: ['GET'])]
    public function backlinks(): Response
    {

        return $this->render('dataforseo/backlinks.html.twig', ['rows' => $this->repository->backlinks($this->tenants->active())]);
    }

    #[Route('/dataforseo/verlorene-links', name: 'dataforseo_lost', methods: ['GET'])]
    public function lost(): Response
    {

        return $this->render('dataforseo/lost.html.twig', ['rows' => $this->repository->lostBacklinks($this->tenants->active())]);
    }

    #[Route('/dataforseo/ideen', name: 'dataforseo_ideas', methods: ['GET'])]
    public function ideas(): Response
    {

        return $this->render('dataforseo/ideas.html.twig', ['rows' => $this->repository->ideas($this->tenants->active())]);
    }

    /**
     * @param list<string> $allowed
     */
    private function choice(Request $request, string $name, array $allowed, string $default): string
    {
        $value = $request->query->getString($name, $default);
        if (!\in_array($value, $allowed, true)) {
            throw new BadRequestHttpException(\sprintf('Ungültiger Wert für „%s“.', $name));
        }

        return $value;
    }

    private function limit(Request $request, int $default): int
    {
        $limit = $request->query->getInt('limit', $default);
        if (!\in_array($limit, KeywordRepository::LIMITS, true)) {
            throw new BadRequestHttpException('Ungültiges Limit.');
        }

        return $limit;
    }
}
