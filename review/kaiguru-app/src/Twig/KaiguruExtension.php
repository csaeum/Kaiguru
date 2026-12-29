<?php

declare(strict_types=1);

namespace App\Twig;

use App\Opportunity\OpportunityType;
use App\Task\CmsType;
use App\Tenant\TenantContext;
use App\Url\HttpUrl;
use Twig\Attribute\AsTwigFilter;
use Twig\Attribute\AsTwigFunction;

final class KaiguruExtension
{
    public function __construct(private readonly TenantContext $tenants)
    {
    }

    #[AsTwigFilter('opp_type_label')]
    public function opportunityTypeLabel(string $type): string
    {
        return OpportunityType::label($type);
    }

    #[AsTwigFilter('url_path')]
    public function urlPath(string $url): string
    {
        return (string) preg_replace('#^https?://[^/]+#', '', $url);
    }

    /**
     * Fremde URLs aus der Datenbank werden nur mit http(s) als Link ausgegeben.
     */
    #[AsTwigFilter('guess_cms_type')]
    public function guessCmsType(?string $url): string
    {
        return CmsType::guess($url);
    }

    #[AsTwigFilter('is_http_url')]
    public function isHttpUrl(?string $url): bool
    {
        return HttpUrl::isValid($url);
    }

    #[AsTwigFunction('has_tenant')]
    public function hasTenant(): bool
    {
        return $this->tenants->hasTenant();
    }

    #[AsTwigFunction('active_tenant')]
    public function activeTenant(): string
    {
        return $this->tenants->active();
    }

    /**
     * @return list<string>
     */
    #[AsTwigFunction('available_tenants')]
    public function availableTenants(): array
    {
        return $this->tenants->available();
    }
}
