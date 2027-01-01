<?php

declare(strict_types=1);

namespace App\Controller;

use App\Crypto\InvalidTokenException;
use App\Security\KaiguruUser;
use App\Task\Agent5Client;
use App\Task\Agent5Failure;
use App\Tenant\CredentialServices;
use App\Tenant\CredentialStore;
use App\Tenant\LanguageSyncMessage;
use App\Tenant\TenantMarkets;
use App\Tenant\TenantProvisioner;
use App\Tenant\TenantProvisionException;
use App\Tenant\TenantRegistry;
use Doctrine\DBAL\Exception\UniqueConstraintViolationException;
use Psr\Log\LoggerInterface;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Mandanten und ihre Zugangsdaten (Projekt-Admin für die eigenen Mandanten, Anlegen nur der Hauptadmin). Zugangsdaten werden feldweise gespeichert,
 * ein leeres Feld ändert nie etwas, und Geheimwerte erscheinen nur maskiert.
 */
final class CredentialsController extends AbstractController
{
    public function __construct(
        private readonly TenantRegistry $registry,
        private readonly CredentialStore $store,
        private readonly Agent5Client $agent5,
        private readonly TenantProvisioner $provisioner,
        private readonly LoggerInterface $logger,
        private readonly TenantMarkets $markets,
    ) {
    }

    #[Route('/admin/tenants', name: 'admin_tenants', methods: ['GET'])]
    public function tenants(): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $visible = array_values(array_filter($this->registry->all(), fn (array $tenant): bool => $this->mayAccessTenant($tenant['slug'])));
        $tenants = array_map(fn (array $tenant): array => $tenant + ['services' => array_keys($this->store->configuredServices($tenant['slug']))], $visible);

        return $this->render('admin/tenants.html.twig', [
            'tenants' => $tenants,
            'can_create' => $this->isGranted('ROLE_ADMIN'),
            'markets' => $this->provisioner->availableMarkets(),
            'template_ready' => $this->provisioner->templateExists(),
        ]);
    }

    #[Route('/admin/tenants/new', name: 'admin_tenants_new', methods: ['POST'])]
    public function create(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_ADMIN');
        $this->checkToken($request, 'tenant-create');
        $slug = strtolower(trim($request->request->getString('slug')));
        $name = trim($request->request->getString('display_name'));
        $rawLocales = $request->request->all()['locales'] ?? [];
        $locales = \is_array($rawLocales) ? array_values(array_filter($rawLocales, '\is_string')) : [];

        if (!TenantProvisioner::isValidSlug($slug)) {
            $this->addFlash('error', 'Der Slug ist nicht erlaubt: nur Kleinbuchstaben, Ziffern und Unterstrich, beginnend mit Buchstabe oder Unterstrich, höchstens 41 Zeichen. Namen wie admin, reviewer, shared oder tenant_template… sind belegt.');

            return $this->redirectToRoute('admin_tenants', [], Response::HTTP_SEE_OTHER);
        }
        if ('' === $name || mb_strlen($name) > 100) {
            $this->addFlash('error', 'Der Anzeigename fehlt oder ist länger als 100 Zeichen.');

            return $this->redirectToRoute('admin_tenants', [], Response::HTTP_SEE_OTHER);
        }

        if ([] === $locales) {
            $this->addFlash('error', 'Es muss mindestens ein Markt gewählt sein.');

            return $this->redirectToRoute('admin_tenants', [], Response::HTTP_SEE_OTHER);
        }

        try {
            $this->registry->create($slug, $name);
        } catch (UniqueConstraintViolationException) {
            $this->addFlash('error', \sprintf('Der Mandant %s existiert bereits.', $slug));

            return $this->redirectToRoute('admin_tenants', [], Response::HTTP_SEE_OTHER);
        }

        try {
            $this->provisioner->provision($slug, $locales);
        } catch (TenantProvisionException $error) {
            // Kein Mandant ohne Schemas: die Registry-Zeile wird wieder entfernt.
            $this->logger->error('Tenant provisioning for {slug} failed: {error}', ['slug' => $slug, 'error' => $error->getMessage()]);
            $this->registry->delete($slug);
            $this->addFlash('error', 'Die Schemas ließen sich nicht anlegen, der Mandant wurde nicht angelegt. '.$error->getMessage());

            return $this->redirectToRoute('admin_tenants', [], Response::HTTP_SEE_OTHER);
        }

        $this->addFlash('success', \sprintf('Mandant %1$s angelegt: Die Schemas %1$s und %1$s_cf haben dieselbe Struktur wie die Vorlage, dazu die allgemeinen Startdaten (Prompts, Feldvorlagen, Sperrliste) für die gewählten Märkte, sonst keine Daten. Sobald es in Zitadel eine Projekt-Rolle namens tenant_%1$s gibt und ein Nutzer sie hat, kann sich dieser Mandant einloggen. Die Pipelines nehmen ihn beim nächsten Lauf mit, sobald die Zugangsdaten stehen.', $slug));

        return $this->redirectToRoute('admin_credentials', ['slug' => $slug], Response::HTTP_SEE_OTHER);
    }

    #[Route('/admin/tenants/{slug}/credentials', name: 'admin_credentials', methods: ['GET'], requirements: ['slug' => '[a-z_][a-z0-9_]*'])]
    public function credentials(string $slug, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $tenant = $this->tenant($slug);
        $tab = $request->query->getString('tab', 'google');
        if (!isset(CredentialServices::GROUPS[$tab])) {
            $tab = 'google';
        }

        $configured = $this->store->configuredServices($slug);
        $definitions = CredentialServices::all();
        $google = 'google' === $tab;
        $services = [];
        try {
            foreach (CredentialServices::GROUPS[$tab]['services'] as $service) {
                $services[] = $this->serviceContext($slug, $service, $definitions[$service], isset($configured[$service]), $google);
            }
            $shared = $google ? $this->sharedGoogle($slug) : null;
        } catch (InvalidTokenException) {
            $this->addFlash('error', 'Die Zugangsdaten lassen sich nicht entschlüsseln. Stimmt der Schlüssel TENANT_CREDENTIALS_ENCRYPTION_KEY?');
            $services = [];
            $shared = null;
        }

        return $this->render('admin/credentials.html.twig', [
            'tenant_row' => $tenant,
            'tabs' => array_map(static fn (array $group): string => $group['label'], CredentialServices::GROUPS),
            'tab' => $tab,
            'services' => $services,
            'shared' => $shared,
            'locale_map' => $this->registry->localeMap($slug),
            'markets' => $this->markets->channels($slug),
        ]);
    }

    #[Route('/admin/tenants/{slug}/credentials/{service}/field/{field}', name: 'admin_credentials_save', methods: ['POST'], requirements: ['slug' => '[a-z_][a-z0-9_]*', 'service' => '[a-z_]+', 'field' => '[a-z_]+'])]
    public function saveField(string $slug, string $service, string $field, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $this->tenant($slug);
        $definition = CredentialServices::all()[$service] ?? throw new NotFoundHttpException('Unbekannter Dienst.');
        $fieldDefinition = null;
        foreach ($definition['fields'] as $candidate) {
            if ($candidate['key'] === $field) {
                $fieldDefinition = $candidate;
            }
        }
        if (null === $fieldDefinition) {
            throw new NotFoundHttpException('Unbekanntes Feld.');
        }

        // Ein leerer Wert ändert nichts: ein unverändert gelassenes Feld darf nie einen echten Wert löschen.
        $raw = trim($request->request->getString('value'));
        if ('' === $raw) {
            $this->addFlash('warning', \sprintf('%s: Kein Wert eingegeben, nichts geändert.', $fieldDefinition['label']));

            return $this->back($slug, $service);
        }

        $value = $raw;
        if ('json' === $fieldDefinition['type']) {
            $value = json_decode($raw, true);
            if (!str_starts_with($raw, '{') || !\is_array($value)) {
                $this->addFlash('error', \sprintf('Ungültiges JSON bei %s: Es muss ein JSON-Objekt in geschweiften Klammern sein.', $fieldDefinition['label']));

                return $this->back($slug, $service);
            }
        }

        $unknown = \is_array($value) ? array_diff(CredentialServices::marketCodes($field, $value), $this->markets->channels($slug)) : [];
        if ([] !== $unknown) {
            $this->addFlash('error', \sprintf('Nichts gespeichert: %s enthält unbekannte Marktcodes (%s). Erlaubt sind: %s.', $fieldDefinition['label'], implode(', ', $unknown), implode(', ', $this->markets->channels($slug))));

            return $this->back($slug, $service);
        }

        try {
            $this->store->setField($slug, $service, $field, $value);
        } catch (InvalidTokenException) {
            $this->addFlash('error', 'Nichts gespeichert: Die bestehenden Zugangsdaten lassen sich nicht entschlüsseln.');

            return $this->back($slug, $service);
        }
        $this->addFlash('success', \sprintf('%s: %s gespeichert.', $definition['label'], $fieldDefinition['label']));

        // Mit Shopware-Zugangsdaten lassen sich die Sprach-UUIDs übernehmen, ein Schreibziel hat dabei Vorrang.
        // Best effort: ein nicht erreichbarer Shop darf das Speichern nicht scheitern lassen.
        if ('shopware_read' === $service || 'shopware_write' === $service) {
            $this->syncLanguages($slug);
        }

        return $this->back($slug, $service);
    }

    #[Route('/admin/tenants/{slug}/credentials/google/shared-client', name: 'admin_credentials_google', methods: ['POST'], requirements: ['slug' => '[a-z_][a-z0-9_]*'])]
    public function saveGoogleShared(string $slug, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $this->tenant($slug);

        $saved = 0;
        try {
            foreach (CredentialServices::GOOGLE_SHARED_KEYS as $key) {
                $value = trim($request->request->getString($key));
                if ('' === $value) {
                    continue;
                }
                // Der Refresh Token bleibt bewusst je Dienst getrennt und wird hier nie angefasst.
                foreach (['gsc', 'google_ads'] as $service) {
                    $this->store->setField($slug, $service, $key, $value);
                }
                ++$saved;
            }
        } catch (InvalidTokenException) {
            $this->addFlash('error', 'Nichts gespeichert: Die bestehenden Zugangsdaten lassen sich nicht entschlüsseln.');

            return $this->back($slug, 'gsc');
        }
        $this->addFlash(0 === $saved ? 'warning' : 'success', 0 === $saved ? 'Kein Wert eingegeben, nichts geändert.' : 'Gemeinsamer OAuth-Client für Search Console und Google Ads gespeichert.');

        return $this->back($slug, 'gsc');
    }

    #[Route('/admin/tenants/{slug}/languages/sync', name: 'admin_languages_sync', methods: ['POST'], requirements: ['slug' => '[a-z_][a-z0-9_]*'])]
    public function languages(string $slug, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $this->tenant($slug);
        $this->syncLanguages($slug);

        return $this->back($slug, 'shopware_read');
    }

    private function syncLanguages(string $slug): void
    {
        try {
            $this->addFlash('success', LanguageSyncMessage::format($this->agent5->syncLanguages($slug)));
        } catch (Agent5Failure $error) {
            $this->addFlash('warning', 'Sprach-Abgleich nicht möglich: '.$error->getMessage());
        }
    }

    /**
     * @param array{label: string, fields: list<array{key: string, label: string, type: 'text'|'json', placeholder: string}>} $definition
     *
     * @return array<string, mixed>
     */
    private function serviceContext(string $slug, string $service, array $definition, bool $configured, bool $google): array
    {
        $values = $configured ? ($this->store->get($slug, $service) ?? []) : [];
        $timestamps = $configured ? $this->store->fieldTimestamps($slug, $service) : [];
        $fields = [];
        foreach ($definition['fields'] as $field) {
            if ($google && \in_array($field['key'], CredentialServices::GOOGLE_SHARED_KEYS, true)) {
                continue;
            }
            $fields[] = $field + [
                'sensitive' => CredentialServices::isSensitive($field['key']),
                'display' => $this->display($field, $values[$field['key']] ?? null),
                'saved_at' => $timestamps[$field['key']] ?? null,
            ];
        }

        return ['service' => $service, 'label' => $definition['label'], 'configured' => $configured, 'fields' => $fields];
    }

    /**
     * Für den Google-Reiter: der gemeinsame OAuth-Client beider Dienste, maskiert.
     *
     * @return array<string, array<string, string|null>>
     */
    private function sharedGoogle(string $slug): array
    {
        $result = [];
        $configured = $this->store->configuredServices($slug);
        $per = [];
        foreach (['gsc', 'google_ads'] as $service) {
            $per[$service] = isset($configured[$service]) ? ($this->store->get($slug, $service) ?? []) : [];
            $per[$service.'_at'] = isset($configured[$service]) ? $this->store->fieldTimestamps($slug, $service) : [];
        }
        foreach (CredentialServices::GOOGLE_SHARED_KEYS as $key) {
            $result[$key] = [
                'gsc' => \is_string($per['gsc'][$key] ?? null) ? CredentialServices::mask($per['gsc'][$key]) : null,
                'gsc_saved_at' => $per['gsc_at'][$key] ?? null,
                'ads' => \is_string($per['google_ads'][$key] ?? null) ? CredentialServices::mask($per['google_ads'][$key]) : null,
                'ads_saved_at' => $per['google_ads_at'][$key] ?? null,
            ];
        }

        return $result;
    }

    /**
     * @param array{key: string, label: string, type: 'text'|'json', placeholder: string} $field
     */
    private function display(array $field, mixed $value): ?string
    {
        if (null === $value) {
            return null;
        }
        if ('json' === $field['type']) {
            return json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) ?: null;
        }
        if (!\is_string($value)) {
            return (string) json_encode($value);
        }

        return CredentialServices::isSensitive($field['key']) ? CredentialServices::mask($value) : $value;
    }

    /**
     * @return array{slug: string, display_name: string, active: bool, created_at: string}
     */
    private function tenant(string $slug): array
    {
        if (!$this->mayAccessTenant($slug)) {
            // 404 statt 403: ein Projekt-Admin erfährt nicht, welche anderen Mandanten es gibt.
            throw new NotFoundHttpException('Mandant nicht gefunden.');
        }

        return $this->registry->find($slug) ?? throw new NotFoundHttpException('Mandant nicht gefunden.');
    }

    /**
     * Der Hauptadmin darf jeden Mandanten, ein Projekt-Admin nur die eigenen aus seinen Rollen.
     */
    private function mayAccessTenant(string $slug): bool
    {
        if ($this->isGranted('ROLE_ADMIN')) {
            return true;
        }
        $user = $this->getUser();

        return $user instanceof KaiguruUser && \in_array($slug, $user->tenants, true);
    }

    private function back(string $slug, string $service): Response
    {
        $tab = 'google';
        foreach (CredentialServices::GROUPS as $key => $group) {
            if (\in_array($service, $group['services'], true)) {
                $tab = $key;
            }
        }

        return $this->redirectToRoute('admin_credentials', ['slug' => $slug, 'tab' => $tab], Response::HTTP_SEE_OTHER);
    }

    private function checkToken(Request $request, string $id = 'credentials'): void
    {
        if (!$this->isCsrfTokenValid($id, $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }
}
