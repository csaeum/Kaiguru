<?php

declare(strict_types=1);

namespace App\Tests\Settings;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * DataForSEO-Einstellungen (Limits je Markt) gegen das echte Schema.
 */
final class DataForSeoSettingsPageTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->db->executeStatement('DELETE FROM demo.dataforseo_own_domains');
        $this->db->executeStatement("INSERT INTO demo.dataforseo_own_domains (sales_channel, urlpattern, sengine, keyword_limit, ai_keyword_limit, keyword_ideas_limit, active) VALUES ('zz', '*.beispiel.test/*', 'google.de', 300, 20, 20, true)");
        $this->loginAs('admin');
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function loginAs(string $role): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], [$role]));
    }

    /**
     * @return array<string, mixed>
     */
    private function row(): array
    {
        $row = $this->db->fetchAssociative("SELECT keyword_limit, ai_keyword_limit, keyword_ideas_limit, active FROM demo.dataforseo_own_domains WHERE sales_channel = 'zz'");
        self::assertIsArray($row);

        return $row;
    }

    /**
     * @param array<string, string> $values
     */
    private function save(array $values): void
    {
        $crawler = $this->client->request('GET', '/settings/dataforseo?tenant=demo');
        $form = $crawler->filter('#domain-zz')->selectButton('Speichern')->form();
        $this->client->submit($form, $values);
    }

    public function testPageShowsTheLimitsOfEveryMarket(): void
    {
        $crawler = $this->client->request('GET', '/settings/dataforseo?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertSame('300', $crawler->filter('#domain-zz input[name=keyword_limit]')->attr('value'));
        self::assertSame('20', $crawler->filter('#domain-zz input[name=ai_keyword_limit]')->attr('value'));
        self::assertSelectorExists('#domain-zz input[name=active][checked]');
    }

    public function testSaveStoresLimitsAndTheSwitch(): void
    {
        $this->save(['keyword_limit' => '150', 'ai_keyword_limit' => '5', 'keyword_ideas_limit' => '0']);

        self::assertResponseRedirects();
        self::assertSame(150, $this->row()['keyword_limit']);
        self::assertSame(5, $this->row()['ai_keyword_limit']);
        self::assertSame(0, $this->row()['keyword_ideas_limit']);
        self::assertTrue($this->row()['active']);
    }

    public function testUncheckedSwitchTurnsTheMarketOff(): void
    {
        $crawler = $this->client->request('GET', '/settings/dataforseo?tenant=demo');
        $form = $crawler->filter('#domain-zz')->selectButton('Speichern')->form();
        $values = $form->getPhpValues();
        unset($values['active']);
        $this->client->request('POST', $form->getUri(), $values);

        self::assertFalse($this->row()['active']);
    }

    public function testRefusesLimitsOutsideTheAllowedRangeAndKeepsTheOldValues(): void
    {
        $this->save(['keyword_limit' => '1001']);
        self::assertSame(300, $this->row()['keyword_limit']);

        $this->save(['keyword_limit' => '-1']);
        self::assertSame(300, $this->row()['keyword_limit']);
    }

    public function testUnknownMarketAndBadTokenAreRefused(): void
    {
        $token = (string) $this->client->request('GET', '/settings/dataforseo?tenant=demo')->filter('input[name=_token]')->attr('value');

        $this->client->request('POST', '/settings/dataforseo/domains/nirgends?tenant=demo', ['_token' => $token, 'keyword_limit' => '1', 'ai_keyword_limit' => '1', 'keyword_ideas_limit' => '1']);
        self::assertResponseStatusCodeSame(404);

        $this->client->request('POST', '/settings/dataforseo/domains/zz?tenant=demo', ['_token' => 'falsch', 'keyword_limit' => '1', 'ai_keyword_limit' => '1', 'keyword_ideas_limit' => '1']);
        self::assertResponseStatusCodeSame(403);
        self::assertSame(300, $this->row()['keyword_limit']);
    }

    public function testOnlyAdminsMayUseThePage(): void
    {
        $this->loginAs('main_user');

        $this->client->request('GET', '/settings/dataforseo?tenant=demo');
        self::assertResponseStatusCodeSame(403);
    }
}
