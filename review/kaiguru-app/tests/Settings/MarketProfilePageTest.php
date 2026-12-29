<?php

declare(strict_types=1);

namespace App\Tests\Settings;

use App\Security\KaiguruUser;
use App\Settings\MarketProfileRepository;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Markt-Profile gegen das echte Schema.
 */
final class MarketProfilePageTest extends WebTestCase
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
        $this->db->executeStatement("DELETE FROM demo_cf.market_profiles WHERE locale = 'zz-ZZ'");
        $this->db->executeStatement("INSERT INTO demo_cf.market_profiles (locale, sales_channel, extra_prompt, glossary) VALUES ('zz-ZZ', 'zz', 'alt', '{\"A\": \"B\"}')");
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
        return (string) $this->client->request('GET', '/settings/markets?tenant=demo')->filter('input[name=_token]')->attr('value');
    }

    /**
     * @return array{extra_prompt: string, glossary: string}
     */
    private function row(): array
    {
        /** @var array{extra_prompt: string, glossary: string} $row */
        $row = $this->db->fetchAssociative("SELECT extra_prompt, glossary::text AS glossary FROM demo_cf.market_profiles WHERE locale = 'zz-ZZ'");

        return $row;
    }

    public function testPageShowsProfileWithGlossaryAsLines(): void
    {
        $crawler = $this->client->request('GET', '/settings/markets?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertSame('alt', trim($crawler->filter('#market-zz-ZZ textarea[name=extra_prompt]')->text()));
        self::assertSame('A | B', trim($crawler->filter('#market-zz-ZZ textarea[name=glossary]')->text()));
    }

    public function testSaveStoresPromptAndParsedGlossary(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/markets?tenant=demo', ['_token' => $token, 'locale' => 'zz-ZZ', 'extra_prompt' => '  Neu  ', 'glossary' => "Hausschuhe | Schlickkappen\nohne Strich\n | leer\nBaby | "]);

        self::assertResponseRedirects();
        $row = $this->row();
        self::assertSame('Neu', $row['extra_prompt']);
        self::assertSame(['Hausschuhe' => 'Schlickkappen'], json_decode($row['glossary'], true));
    }

    public function testEmptyGlossaryIsStoredAsObject(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/markets?tenant=demo', ['_token' => $token, 'locale' => 'zz-ZZ', 'extra_prompt' => 'x', 'glossary' => '']);

        self::assertSame('{}', $this->row()['glossary']);
    }

    public function testUnknownLocaleIsNotFound(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/markets?tenant=demo', ['_token' => $token, 'locale' => 'xx-XX', 'extra_prompt' => 'x']);

        self::assertResponseStatusCodeSame(404);
    }

    public function testReviewerAndWrongTokenAreRejected(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/markets?tenant=demo', ['_token' => 'falsch', 'locale' => 'zz-ZZ', 'extra_prompt' => 'x']);
        self::assertResponseStatusCodeSame(403);

        $this->loginAs('main_user');
        $this->client->request('GET', '/settings/markets?tenant=demo');
        self::assertResponseStatusCodeSame(403);
        $this->client->request('POST', '/settings/markets?tenant=demo', ['_token' => $token, 'locale' => 'zz-ZZ', 'extra_prompt' => 'x']);
        self::assertResponseStatusCodeSame(403);
        self::assertSame('alt', $this->row()['extra_prompt']);
    }

    public function testParseGlossarySplitsOnFirstPipeOnly(): void
    {
        self::assertSame(['a' => 'b | c'], MarketProfileRepository::parseGlossary("a | b | c\r\n"));
    }
}
