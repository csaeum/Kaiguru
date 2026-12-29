<?php

declare(strict_types=1);

namespace App\Tenant;

use App\Security\KaiguruUser;
use Symfony\Bundle\SecurityBundle\Security;
use Symfony\Component\EventDispatcher\Attribute\AsEventListener;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpKernel\Event\RequestEvent;
use Symfony\Component\HttpKernel\KernelEvents;
use Symfony\Component\Routing\Generator\UrlGeneratorInterface;

/**
 * Solange es keinen Mandanten gibt, hat nur die Mandantenverwaltung etwas anzuzeigen.
 * Der Hauptadmin landet deshalb von jeder Seite dort und kann den ersten Mandanten anlegen.
 */
final class FirstTenantRedirect
{
    public function __construct(
        private readonly Security $security,
        private readonly TenantContext $tenants,
        private readonly UrlGeneratorInterface $urls,
    ) {
    }

    // Priority 0: after the router and the firewall.
    #[AsEventListener(KernelEvents::REQUEST, priority: 0)]
    public function __invoke(RequestEvent $event): void
    {
        if (!$event->isMainRequest()) {
            return;
        }

        $route = $event->getRequest()->attributes->getString('_route');
        if ('' === $route || str_starts_with($route, '_') || str_starts_with($route, 'admin_') || str_contains($route, 'logout')) {
            return;
        }

        $user = $this->security->getUser();
        if ($user instanceof KaiguruUser && $user->isAdmin() && !$this->tenants->hasTenant()) {
            $event->setResponse(new RedirectResponse($this->urls->generate('admin_tenants')));
        }
    }
}
