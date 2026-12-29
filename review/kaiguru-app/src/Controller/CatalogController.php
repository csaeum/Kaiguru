<?php

declare(strict_types=1);

namespace App\Controller;

use App\Catalog\CatalogRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use App\Url\HttpUrl;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\InputBag;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Pflege von Produkten und Kategorien. Beides unterscheidet sich nur in den Feldern, darum ein Controller.
 */
final class CatalogController extends AbstractController
{
    private const KINDS = [
        'products' => ['cms_type' => 'shopware_product', 'route' => 'product_detail'],
        'categories' => ['cms_type' => 'shopware_category', 'route' => 'category_detail'],
    ];

    public function __construct(
        private readonly CatalogRepository $catalog,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/products', name: 'products', methods: ['GET'])]
    public function products(Request $request): Response
    {
        $notEnriched = '1' === $request->query->getString('not_enriched');

        return $this->render('catalog/products.html.twig', [
            'items' => $this->catalog->products($this->tenants->active(), $notEnriched),
            'not_enriched' => $notEnriched,
        ]);
    }

    #[Route('/products/{id}', name: 'product_detail', methods: ['GET'])]
    public function product(string $id, Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $this->channel($request->query);

        return $this->render('catalog/product.html.twig', [
            'product' => $this->catalog->product($tenant, $id, $channel) ?? throw $this->createNotFoundException('Produkt nicht gefunden.'),
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'competitor_urls' => $this->catalog->competitorUrls($tenant, 'shopware_product', $id, $channel),
            'kind' => 'products',
            'id' => $id,
        ]);
    }

    #[Route('/products/{id}/save', name: 'product_save', methods: ['POST'])]
    public function saveProduct(string $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $channel = $this->channel($request->request);
        if (null === $this->catalog->product($tenant, $id, $channel)) {
            throw $this->createNotFoundException('Produkt nicht gefunden.');
        }

        $input = $request->request;
        foreach (['image_urls', 'pdf_paths', 'notes', 'missing_data_hints'] as $field) {
            // A form that lost a field must not silently empty the stored data.
            if (!$input->has($field)) {
                throw new BadRequestHttpException('Werte fehlen.');
            }
        }

        $this->catalog->saveProduct(
            $tenant,
            $id,
            $channel,
            self::lines($input->getString('image_urls')),
            self::lines($input->getString('pdf_paths')),
            trim($input->getString('notes')) ?: null,
            trim($input->getString('missing_data_hints')) ?: null,
        );
        $this->addFlash('success', 'Gespeichert.');

        return $this->toDetail('products', $id, $tenant, $channel);
    }

    #[Route('/categories', name: 'categories', methods: ['GET'])]
    public function categories(): Response
    {
        return $this->render('catalog/categories.html.twig', ['items' => $this->catalog->categories($this->tenants->active())]);
    }

    #[Route('/categories/{id}', name: 'category_detail', methods: ['GET'])]
    public function category(string $id, Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $this->channel($request->query);

        return $this->render('catalog/category.html.twig', [
            'category' => $this->catalog->category($tenant, $id, $channel) ?? throw $this->createNotFoundException('Kategorie nicht gefunden.'),
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'competitor_urls' => $this->catalog->competitorUrls($tenant, 'shopware_category', $id, $channel),
            'kind' => 'categories',
            'id' => $id,
        ]);
    }

    #[Route('/categories/{id}/save', name: 'category_save', methods: ['POST'])]
    public function saveCategory(string $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $channel = $this->channel($request->request);
        if (null === $this->catalog->category($tenant, $id, $channel)) {
            throw $this->createNotFoundException('Kategorie nicht gefunden.');
        }
        if (!$request->request->has('missing_data_hints')) {
            throw new BadRequestHttpException('Werte fehlen.');
        }

        $this->catalog->saveCategory($tenant, $id, $channel, trim($request->request->getString('missing_data_hints')) ?: null);
        $this->addFlash('success', 'Gespeichert.');

        return $this->toDetail('categories', $id, $tenant, $channel);
    }

    #[Route('/{kind<products|categories>}/{id}/competitor-urls', name: 'competitor_url_add', methods: ['POST'])]
    public function addCompetitorUrl(string $kind, string $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $channel = $this->channel($request->request);
        $url = trim($request->request->getString('url'));
        if (!HttpUrl::isValid($url)) {
            $this->addFlash('error', 'Bitte eine vollständige Adresse mit http oder https angeben.');
        } else {
            $this->catalog->addCompetitorUrl(
                $tenant,
                self::KINDS[$kind]['cms_type'],
                $id,
                $url,
                trim($request->request->getString('label')) ?: null,
                $request->request->has('all_channels') ? 'all' : $channel,
            );
        }

        return $this->toDetail($kind, $id, $tenant, $channel);
    }

    #[Route('/{kind<products|categories>}/{id}/competitor-urls/{entryId<\d+>}/delete', name: 'competitor_url_delete', methods: ['POST'])]
    public function deleteCompetitorUrl(string $kind, string $id, int $entryId, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        $this->catalog->deleteCompetitorUrl($tenant, self::KINDS[$kind]['cms_type'], $id, $entryId);

        return $this->toDetail($kind, $id, $tenant, $this->channel($request->request));
    }

    /**
     * @return list<string>
     */
    private static function lines(string $value): array
    {
        return array_values(array_filter(array_map(trim(...), explode("\n", $value)), static fn (string $line): bool => '' !== $line));
    }

    /**
     * @param InputBag<string> $input
     */
    private function channel(InputBag $input): string
    {
        $channel = $input->getString('sales_channel', $this->markets->defaultChannel($this->tenants->active()));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        return $channel;
    }

    private function checkToken(Request $request): void
    {
        if (!$this->isCsrfTokenValid('catalog', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }

    private function toDetail(string $kind, string $id, string $tenant, string $channel): Response
    {
        return $this->redirectToRoute(self::KINDS[$kind]['route'], ['id' => $id, 'tenant' => $tenant, 'sales_channel' => $channel], Response::HTTP_SEE_OTHER);
    }
}
