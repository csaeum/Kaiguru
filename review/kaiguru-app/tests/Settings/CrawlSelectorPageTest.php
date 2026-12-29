<?php

declare(strict_types=1);

namespace App\Tests\Settings;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Crawl-Selektoren gegen das echte Schema.
 */
final class CrawlSelectorPageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo_cf.cf_crawl_selectors WHERE content_type LIKE 'zz_%'");
        $this->db->executeStatement("INSERT INTO demo_cf.cf_crawl_selectors (content_type, container_selector, label) VALUES ('zz_alt', '.alt', 'Alt')");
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

    private function token(): string
    {
        return (string) $this->client->request('GET', '/settings/crawl-selectors?tenant=demo')->filter('input[name=_token]')->attr('value');
    }

    private function selector(string $type): mixed
    {
        return $this->db->fetchOne('SELECT container_selector FROM demo_cf.cf_crawl_selectors WHERE content_type = ?', [$type]);
    }

    public function testPageListsSelectors(): void
    {
        $crawler = $this->client->request('GET', '/settings/crawl-selectors?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('zz_alt', $crawler->text());
        self::assertSame('.alt', $crawler->filter('input[name=container_selector][aria-label="CSS-Selektor für zz_alt"]')->attr('value'));
    }

    public function testSaveCreatesAndUpdates(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/crawl-selectors?tenant=demo', ['_token' => $token, 'content_type' => 'zz_neu', 'container_selector' => ' .neu ', 'label' => 'Neu']);
        self::assertResponseRedirects();
        self::assertSame('.neu', $this->selector('zz_neu'));

        $this->client->request('POST', '/settings/crawl-selectors?tenant=demo', ['_token' => $token, 'content_type' => 'zz_alt', 'container_selector' => '.geaendert']);
        self::assertSame('.geaendert', $this->selector('zz_alt'));
    }

    public function testInvalidInputIsRejected(): void
    {
        $token = $this->token();
        foreach ([['', '.x'], ['zz_x', ''], ['Zz X', '.x'], ['zz_x', str_repeat('a', 501)]] as [$type, $css]) {
            $this->client->request('POST', '/settings/crawl-selectors?tenant=demo', ['_token' => $token, 'content_type' => $type, 'container_selector' => $css]);
            self::assertResponseStatusCodeSame(400);
        }
        self::assertFalse($this->selector('zz_x'));
    }

    public function testDeleteRemovesAndUnknownIsNotFound(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/crawl-selectors/zz_alt/delete?tenant=demo', ['_token' => $token]);
        self::assertResponseRedirects();
        self::assertFalse($this->selector('zz_alt'));

        $this->client->request('POST', '/settings/crawl-selectors/zz_alt/delete?tenant=demo', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);
    }

    public function testReviewerAndWrongTokenAreRejected(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/crawl-selectors/zz_alt/delete?tenant=demo', ['_token' => 'falsch']);
        self::assertResponseStatusCodeSame(403);

        $this->loginAs('main_user');
        $this->client->request('GET', '/settings/crawl-selectors?tenant=demo');
        self::assertResponseStatusCodeSame(403);
        $this->client->request('POST', '/settings/crawl-selectors?tenant=demo', ['_token' => $token, 'content_type' => 'zz_neu', 'container_selector' => '.x']);
        self::assertResponseStatusCodeSame(403);
        $this->client->request('POST', '/settings/crawl-selectors/zz_alt/delete?tenant=demo', ['_token' => $token]);
        self::assertResponseStatusCodeSame(403);
        self::assertSame('.alt', $this->selector('zz_alt'));
    }
}
