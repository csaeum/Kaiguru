<?php

declare(strict_types=1);

namespace App\Tests\Security;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use PHPUnit\Framework\Attributes\DataProvider;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;
use Symfony\Component\Routing\RouterInterface;

/**
 * Rechtestufen gegen jede Route (Issue #507). Die Tabelle unten ist die einzige Stelle, an der die
 * Mindeststufe einer Route steht. Eine neue Route ohne Eintrag macht testEveryRouteHasALevel rot,
 * damit sie nicht unbemerkt für alle offen oder für niemanden erreichbar ist.
 *
 * Geprüft wird nur, ob die Stufe die Route betreten darf. Ob die Seite danach ihre Aufgabe erfüllt,
 * prüfen die Seitentests. POST-Anfragen tragen bewusst kein Formular-Token, ein 403 wegen des Tokens
 * zählt deshalb nicht als Rechte-Verweigerung (unterschieden am Text der Ablehnung).
 */
final class AccessMatrixTest extends WebTestCase
{
    private const VIEWER = 'viewer';
    private const USER = 'main_user';
    private const PROJECT_ADMIN = 'project_admin';
    private const ADMIN = 'admin';

    /** Aufsteigend: jede Stufe darf, was die davor darf. */
    private const ORDER = [self::VIEWER, self::USER, self::PROJECT_ADMIN, self::ADMIN];

    /** Ohne Anmeldung erreichbar, nicht Teil der Stufen. */
    private const PUBLIC = ['home', 'health', 'login', 'auth_callback'];

    /**
     * Route => Mindeststufe.
     */
    private const MINIMUM = [
        // Ansehen und Analyse: jede Stufe.
        'board' => self::VIEWER,
        'categories' => self::VIEWER,
        'category_detail' => self::VIEWER,
        'channel_correlation' => self::VIEWER,
        'content_cluster' => self::VIEWER,
        'content_hierarchy' => self::VIEWER,
        'crawl_export' => self::VIEWER,
        'crawl_export_download' => self::VIEWER,
        'dataforseo' => self::VIEWER,
        'dataforseo_backlinks' => self::VIEWER,
        'dataforseo_ideas' => self::VIEWER,
        'dataforseo_keywords' => self::VIEWER,
        'dataforseo_keyword_detail' => self::VIEWER,
        'dataforseo_ai' => self::VIEWER,
        'dataforseo_ai_detail' => self::VIEWER,
        'dataforseo_gaps' => self::VIEWER,
        'dataforseo_lost' => self::VIEWER,
        'ads' => self::VIEWER,
        'ads_campaigns' => self::VIEWER,
        'ads_keywords' => self::VIEWER,
        'ads_overlap' => self::VIEWER,
        'matomo' => self::VIEWER,
        'opportunities' => self::VIEWER,
        'opportunity_detail' => self::VIEWER,
        'products' => self::VIEWER,
        'product_detail' => self::VIEWER,
        'published' => self::VIEWER,
        'search_console' => self::VIEWER,
        'search_console_ai' => self::VIEWER,
        'shopware' => self::VIEWER,
        'visibility_compare' => self::VIEWER,
        'structured_data' => self::VIEWER,
        'summary' => self::VIEWER,
        'technical_seo' => self::VIEWER,
        'impact' => self::VIEWER,
        'task_detail' => self::VIEWER,
        'trash' => self::VIEWER,

        // Bedienen: User und höher. Jede schreibende Route landet mindestens hier.
        'task_new' => self::USER,
        'task_create' => self::USER,
        'task_auto_advance' => self::USER,
        'task_delete' => self::USER,
        'task_discover' => self::USER,
        'task_reset' => self::USER,
        'task_status' => self::USER,
        'task_target_erlebniswelt' => self::USER,
        'task_target_keyword' => self::USER,
        'backup_restore' => self::USER,
        'draft_edit' => self::USER,
        'draft_approve' => self::USER,
        'draft_field' => self::USER,
        'draft_reject' => self::USER,
        'draft_save' => self::USER,
        'field_toggle' => self::USER,
        'opportunity_accept' => self::USER,
        'opportunity_ignore' => self::USER,
        'category_save' => self::USER,
        'product_save' => self::USER,
        'competitor_url_add' => self::USER,
        'competitor_url_delete' => self::USER,
        'trash_restore' => self::USER,

        // Einstellungen und die Zugangsdaten der eigenen Mandanten: Projekt-Admin und höher.
        'blocklist_add' => self::PROJECT_ADMIN,
        'blocklist_delete' => self::PROJECT_ADMIN,
        'blocklist_toggle' => self::PROJECT_ADMIN,
        'field_control' => self::PROJECT_ADMIN,
        'field_instruction' => self::PROJECT_ADMIN,
        'competitors' => self::PROJECT_ADMIN,
        'competitor_create' => self::PROJECT_ADMIN,
        'competitor_delete' => self::PROJECT_ADMIN,
        'competitor_limit' => self::PROJECT_ADMIN,
        'competitor_status' => self::PROJECT_ADMIN,
        'settings_crawl_selectors' => self::PROJECT_ADMIN,
        'settings_crawl_selector_save' => self::PROJECT_ADMIN,
        'settings_crawl_selector_delete' => self::PROJECT_ADMIN,
        'settings_markets' => self::PROJECT_ADMIN,
        'settings_market_save' => self::PROJECT_ADMIN,
        'settings_prompts' => self::PROJECT_ADMIN,
        'settings_prompt_save' => self::PROJECT_ADMIN,
        'settings_prompt_reset' => self::PROJECT_ADMIN,
        'settings_terms' => self::PROJECT_ADMIN,
        'settings_term_save' => self::PROJECT_ADMIN,
        'settings_term_delete' => self::PROJECT_ADMIN,
        'settings_term_glossary' => self::PROJECT_ADMIN,
        'settings_term_wikidata_clear' => self::PROJECT_ADMIN,
        'settings_term_wikidata_confirm' => self::PROJECT_ADMIN,
        'settings_term_wikidata_set' => self::PROJECT_ADMIN,
        'admin_tenants' => self::PROJECT_ADMIN,
        'admin_credentials' => self::PROJECT_ADMIN,
        'admin_credentials_google' => self::PROJECT_ADMIN,
        'admin_credentials_save' => self::PROJECT_ADMIN,
        'admin_languages_sync' => self::PROJECT_ADMIN,
        'trash_delete' => self::PROJECT_ADMIN,

        // Plattform: nur der Hauptadmin.
        'admin_tenants_new' => self::ADMIN,
        'pipeline_health' => self::ADMIN,
        'dataforseo_costs' => self::ADMIN,
        'settings_dataforseo' => self::ADMIN,
        'settings_dataforseo_save' => self::ADMIN,
    ];

    /** Werte für die Platzhalter im Pfad. */
    private const PARAMETERS = [
        'id' => 999999,
        'draftId' => 999999,
        'backupId' => 999999,
        'entryId' => 999999,
        'slug' => 'demo',
        'service' => 'shopware_read',
        'field' => 'api_url',
        'fieldKey' => 'title',
        'channel' => 'de',
        'sales_channel' => 'de',
        'key' => 'agent3_system',
        'contentType' => 'category',
        'kind' => 'products',
    ];

    private KernelBrowser $client;
    private Connection $db;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    public function testEveryRouteHasALevel(): void
    {
        $routes = array_keys(static::getContainer()->get(RouterInterface::class)->getRouteCollection()->all());
        $routes = array_values(array_filter($routes, static fn (string $name): bool => !str_starts_with($name, '_')));

        $known = [...array_keys(self::MINIMUM), ...self::PUBLIC];
        sort($routes);
        sort($known);

        self::assertSame([], array_values(array_diff($routes, $known)), 'Route ohne Eintrag in AccessMatrixTest::MINIMUM. Welche Stufe braucht sie?');
        self::assertSame([], array_values(array_diff($known, $routes)), 'Eintrag in AccessMatrixTest::MINIMUM ohne Route.');
    }

    /**
     * @return iterable<string, array{string, string}>
     */
    public static function routes(): iterable
    {
        foreach (self::MINIMUM as $route => $minimum) {
            yield $route => [$route, $minimum];
        }
    }

    #[DataProvider('routes')]
    public function testEachLevelIsAllowedOrRefusedAsTheTableSays(string $route, string $minimum): void
    {
        foreach (self::ORDER as $level) {
            $this->login($level);
            $this->call($route);

            $shouldBeRefused = array_search($level, self::ORDER, true) < array_search($minimum, self::ORDER, true);
            self::assertSame(
                $shouldBeRefused,
                $this->refusedForRole(),
                \sprintf('%s als %s: erwartet %s', $route, $level, $shouldBeRefused ? 'verweigert' : 'erlaubt'),
            );
        }
    }

    public function testViewerIsRefusedOnEveryWritingRouteWhateverTheTableSays(): void
    {
        $this->login(self::VIEWER);
        $checked = 0;
        foreach (static::getContainer()->get(RouterInterface::class)->getRouteCollection()->all() as $name => $route) {
            if (str_starts_with($name, '_') || [] === array_intersect($route->getMethods(), ['POST', 'PUT', 'PATCH', 'DELETE'])) {
                continue;
            }
            $this->call($name);
            self::assertTrue($this->refusedForRole(), $name.' darf für Nur-Lesen nicht schreiben.');
            ++$checked;
        }

        self::assertGreaterThan(40, $checked, 'Zu wenige schreibende Routen gefunden, der Test prüft nichts.');
    }

    public function testAnonymousIsSentToTheLogin(): void
    {
        foreach (array_keys(self::MINIMUM) as $route) {
            $this->call($route);
            $status = $this->client->getResponse()->getStatusCode();
            self::assertContains($status, [302, 401], $route.' ist ohne Anmeldung erreichbar (Status '.$status.').');
        }
    }

    private function login(string $level): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], [$level]));
    }

    private function call(string $route): void
    {
        $router = static::getContainer()->get(RouterInterface::class);
        $definition = $router->getRouteCollection()->get($route);
        \assert(null !== $definition);
        $variables = $definition->compile()->getVariables();
        $parameters = ['tenant' => 'demo'];
        foreach ($variables as $variable) {
            $parameters[$variable] = self::PARAMETERS[$variable] ?? throw new \LogicException(\sprintf('Kein Testwert für {%s} (Route %s).', $variable, $route));
        }
        $methods = $definition->getMethods();
        $method = [] === $methods ? 'GET' : $methods[0];

        $this->client->request($method, $router->generate($route, $parameters));
    }

    /**
     * Ein 403 wegen der Stufe nennt die fehlende Rolle. Ein 403 wegen eines falschen Formular-Tokens nicht.
     */
    private function refusedForRole(): bool
    {
        $response = $this->client->getResponse();

        return 403 === $response->getStatusCode() && str_contains((string) $response->getContent(), "doesn't have ROLE_");
    }
}
