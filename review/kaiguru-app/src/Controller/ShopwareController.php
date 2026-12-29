<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\LineChartFactory;
use App\Chart\ShopwareChartRepository;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Shopware: Bestellungen, Umsatz und verkaufte Menge je Markt (Momentaufnahme).
 */
final class ShopwareController extends AbstractController
{
    public function __construct(
        private readonly ShopwareChartRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/shopware', name: 'shopware', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $channel = $request->query->getString('sales_channel', '');
        if ('' !== $channel && !\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }
        $rows = $this->repository->salesByChannel($this->tenants->active(), '' === $channel ? null : $channel);

        return $this->render('chart/shopware.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'rows' => $rows,
            'total' => [
                'products' => array_sum(array_column($rows, 'products')),
                'orders' => array_sum(array_column($rows, 'orders')),
                'revenue' => array_sum(array_column($rows, 'revenue')),
                'quantity' => array_sum(array_column($rows, 'quantity')),
            ],
            'revenue' => [] === $rows ? null : $this->charts->bars(array_column($rows, 'channel'), array_column($rows, 'revenue'), 'Umsatz brutto in €', '#16a34a'),
            'orders' => [] === $rows ? null : $this->charts->bars(array_column($rows, 'channel'), array_map('floatval', array_column($rows, 'orders')), 'Bestellungen', '#2563eb'),
        ]);
    }
}
