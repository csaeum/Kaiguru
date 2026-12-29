<?php

declare(strict_types=1);

namespace App\Controller;

use App\Settings\FieldControlRepository;
use App\Tenant\TenantContext;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;
use Symfony\Component\Routing\Attribute\Route;

/**
 * Feldsteuerung. Die Verwaltungsseite ist ab Projekt-Admin. Der einzelne Schalter "Agent 5 darf dieses
 * Feld schreiben" ist dagegen schon für User da, weil er direkt auf der Aufgaben-Seite sitzt.
 */
final class FieldControlController extends AbstractController
{
    public function __construct(
        private readonly FieldControlRepository $fields,
        private readonly TenantContext $tenants,
    ) {
    }

    #[Route('/admin/fields', name: 'field_control', methods: ['GET'])]
    public function index(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $tenant = $this->tenants->active();
        $erlebniswelt = $request->query->getString('ew');
        $grouped = [];
        foreach ($this->fields->fields($tenant, '' === $erlebniswelt ? null : $erlebniswelt) as $field) {
            $grouped[$field['erlebniswelt']][] = $field;
        }

        return $this->render('settings/fields.html.twig', [
            'grouped' => $grouped,
            'erlebniswelten' => $this->fields->erlebniswelten($tenant),
            'active_ew' => $erlebniswelt,
            'blocklist' => $this->fields->blocklist($tenant),
        ]);
    }

    #[Route('/fields/{id<\d+>}/toggle', name: 'field_toggle', methods: ['POST'])]
    public function toggle(int $id, Request $request): Response
    {
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        if ($this->fields->setActive($tenant, $id, '' !== $request->request->getString('active'))) {
            $this->addFlash('success', 'Gespeichert.');
        } else {
            $this->addFlash('warning', 'Das Feld ist gesperrt oder existiert nicht.');
        }

        return $this->back($request, $tenant);
    }

    #[Route('/admin/fields/{id<\d+>}/instruction', name: 'field_instruction', methods: ['POST'])]
    public function instruction(int $id, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        if (!$this->fields->setInstruction($tenant, $id, $request->request->getString('instruction'))) {
            throw $this->createNotFoundException('Feld nicht gefunden.');
        }
        $this->addFlash('success', 'Anweisung gespeichert.');

        return $this->redirectToRoute('field_control', ['tenant' => $tenant, 'ew' => $request->query->getString('ew'), '_fragment' => 'field-'.$id], Response::HTTP_SEE_OTHER);
    }

    #[Route('/admin/blocklist/add', name: 'blocklist_add', methods: ['POST'])]
    public function blockAdd(Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $pattern = trim($request->request->getString('pattern'));
        $matchOn = $request->request->getString('match_on', 'field_key');
        if ('' === $pattern || !\in_array($matchOn, FieldControlRepository::MATCH_ON, true)) {
            throw new BadRequestHttpException('Muster oder Art ungültig.');
        }
        $tenant = $this->tenants->active();
        $this->fields->addBlock($tenant, $pattern, $matchOn, $request->request->getString('reason'));
        $this->addFlash('success', $this->blockedMessage('Sperre gespeichert.', $this->fields->applyBlocklist($tenant)));

        return $this->blocklistRedirect($tenant);
    }

    #[Route('/admin/blocklist/{id<\d+>}/toggle', name: 'blocklist_toggle', methods: ['POST'])]
    public function blockToggle(int $id, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        if (!$this->fields->setBlockActive($tenant, $id, '' !== $request->request->getString('active'))) {
            throw $this->createNotFoundException('Eintrag nicht gefunden.');
        }
        if ('' !== $request->request->getString('active')) {
            $this->addFlash('success', $this->blockedMessage('Sperre aktiviert.', $this->fields->applyBlocklist($tenant)));
        } else {
            $this->addFlash('success', 'Sperre deaktiviert. Bereits gesperrte Felder bleiben gesperrt, bis die Felderkennung erneut läuft.');
        }

        return $this->blocklistRedirect($tenant);
    }

    #[Route('/admin/blocklist/{id<\d+>}/delete', name: 'blocklist_delete', methods: ['POST'])]
    public function blockDelete(int $id, Request $request): Response
    {
        $this->denyAccessUnlessGranted('ROLE_PROJECT_ADMIN');
        $this->checkToken($request);
        $tenant = $this->tenants->active();
        if (!$this->fields->deleteBlock($tenant, $id)) {
            throw $this->createNotFoundException('Eintrag nicht gefunden.');
        }
        $this->addFlash('success', 'Eintrag gelöscht.');

        return $this->blocklistRedirect($tenant);
    }

    private function blockedMessage(string $prefix, int $count): string
    {
        return 0 === $count ? $prefix.' Kein vorhandenes Feld getroffen.' : \sprintf('%s %d vorhandene Felder wurden gesperrt.', $prefix, $count);
    }

    private function checkToken(Request $request): void
    {
        if (!$this->isCsrfTokenValid('field-control', $request->request->getString('_token'))) {
            throw new AccessDeniedHttpException('Ungültiges Formular-Token.');
        }
    }

    private function blocklistRedirect(string $tenant): Response
    {
        return $this->redirectToRoute('field_control', ['tenant' => $tenant, '_fragment' => 'blocklist'], Response::HTTP_SEE_OTHER);
    }

    /**
     * Zurück zur Aufgaben-Seite, wenn der Schalter von dort kam. Nur ein Pfad der eigenen App ist erlaubt.
     */
    private function back(Request $request, string $tenant): Response
    {
        $next = $request->request->getString('next');
        if (1 === preg_match('~^/(?![/\\\\])[^\r\n]*$~', $next)) {
            return $this->redirect($next, Response::HTTP_SEE_OTHER);
        }

        return $this->redirectToRoute('field_control', ['tenant' => $tenant, 'ew' => $request->request->getString('ew')], Response::HTTP_SEE_OTHER);
    }
}
