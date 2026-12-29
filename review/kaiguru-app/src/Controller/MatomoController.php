<?php

declare(strict_types=1);

namespace App\Controller;

use App\Chart\LineChartFactory;
use App\Chart\MatomoChartRepository;
use App\Chart\Period;
use App\Tenant\TenantContext;
use App\Tenant\TenantMarkets;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Matomo: Besuche, KI-Sichtbarkeit und Conversions je Markt.
 */
final class MatomoController extends AbstractController
{
    public function __construct(
        private readonly MatomoChartRepository $repository,
        private readonly TenantContext $tenants,
        private readonly TenantMarkets $markets,
        private readonly LineChartFactory $charts,
    ) {
    }

    #[Route('/matomo', name: 'matomo', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $tenant = $this->tenants->active();
        $channel = $request->query->getString('sales_channel', $this->markets->defaultChannel($tenant));
        if (!\in_array($channel, $this->markets->channels($this->tenants->active()), true)) {
            throw new BadRequestHttpException('Unbekannter Markt.');
        }

        $period = Period::fromRequest($request, 90);
        $visits = $this->repository->visits($tenant, $channel, $period);
        $visitDays = array_column($visits, 'd');

        $referrals = LineChartFactory::pivot($this->repository->aiReferrals($tenant, $channel, $period));

        $agents = $this->repository->humanVsAgent($tenant, $channel, $period);
        $visibility = $this->repository->aiVisibility($tenant, $channel, $period);
        $visibilityDays = array_keys($visibility);
        $goals = $this->repository->goals($tenant, $channel, $period);

        return $this->render('chart/matomo.html.twig', [
            'channel' => $channel,
            'channels' => $this->markets->channels($this->tenants->active()),
            'period' => $period,
            'visits' => [] === $visits ? null : $this->charts->create($visitDays, [
                ['label' => 'Besuche', 'data' => array_column($visits, 'visits'), 'color' => '#2563eb'],
                ['label' => 'Unique Visitors', 'data' => array_column($visits, 'unique'), 'color' => '#16a34a'],
            ], 'Besuche'),
            'behaviour' => [] === $visits ? null : $this->charts->create($visitDays, [
                ['label' => 'Bounce-Rate in %', 'data' => array_column($visits, 'bounce'), 'color' => '#dc2626'],
                ['label' => 'Aktionen pro Besuch', 'data' => array_column($visits, 'actions'), 'color' => '#7c3aed', 'axis' => 'y1'],
            ], 'Bounce-Rate in %', 'Aktionen pro Besuch'),
            'referrals' => [] === $referrals['series'] ? null : $this->charts->create($referrals['labels'], $referrals['series'], 'Besuche'),
            'agents' => [] === $agents ? null : $this->charts->create(array_column($agents, 'd'), [
                ['label' => 'Mensch', 'data' => array_column($agents, 'human'), 'color' => '#2563eb'],
                ['label' => 'KI-Agent', 'data' => array_column($agents, 'agent'), 'color' => '#f59e0b', 'axis' => 'y1'],
            ], 'Besuche Mensch', 'Besuche KI-Agent'),
            'ai_visibility' => [] === $visibility ? null : $this->charts->create($visibilityDays, [
                ['label' => 'Zitier-Anteil (0 bis 1)', 'data' => array_values($visibility), 'color' => '#0891b2'],
            ], 'Zitier-Anteil'),
            'chatbot_pages' => $this->repository->chatbotPages($tenant, $channel, $period),
            'goals' => [] === $goals ? null : $this->charts->create(array_column($goals, 'd'), [
                ['label' => 'Conversions', 'data' => array_column($goals, 'conversions'), 'color' => '#16a34a'],
                ['label' => 'Umsatz in €', 'data' => array_column($goals, 'revenue'), 'color' => '#f59e0b', 'axis' => 'y1'],
            ], 'Conversions', 'Umsatz in €'),
            'page_conversions' => $this->repository->pageConversions($tenant, $channel, $period),
        ]);
    }
}
