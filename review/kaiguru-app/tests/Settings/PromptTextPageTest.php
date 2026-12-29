<?php

declare(strict_types=1);

namespace App\Tests\Settings;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Prompt-Texte gegen das echte Schema: Anzeige, Speichern, Zurücksetzen von der Datei, Rechte.
 */
final class PromptTextPageTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;
    private string $directory;

    protected function setUp(): void
    {
        $this->directory = sys_get_temp_dir().'/kaiguru-prompts-'.bin2hex(random_bytes(4));
        mkdir($this->directory);
        file_put_contents($this->directory.'/house_style.txt', "# Rolle aus der Datei\n");
        putenv('REFERENCE_PROMPT_DIR='.$this->directory);
        $_SERVER['REFERENCE_PROMPT_DIR'] = $_ENV['REFERENCE_PROMPT_DIR'] = $this->directory;

        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->db->executeStatement("DELETE FROM demo_cf.prompt_texts WHERE prompt_key IN ('house_style', 'zz_ohne_datei')");
        $this->db->executeStatement("INSERT INTO demo_cf.prompt_texts (prompt_key, category, description, body) VALUES ('house_style', 'projekt', 'Haupt', 'alt'), ('zz_ohne_datei', 'zz-neu', '', 'x')");
        $this->loginAs('admin');
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        @unlink($this->directory.'/house_style.txt');
        @rmdir($this->directory);
        putenv('REFERENCE_PROMPT_DIR');
        unset($_SERVER['REFERENCE_PROMPT_DIR'], $_ENV['REFERENCE_PROMPT_DIR']);
        parent::tearDown();
    }

    private function loginAs(string $role): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], [$role]));
    }

    private function token(): string
    {
        return (string) $this->client->request('GET', '/settings/prompts?tenant=demo')->filter('input[name=_token]')->attr('value');
    }

    private function body(string $key): string
    {
        return (string) $this->db->fetchOne('SELECT body FROM demo_cf.prompt_texts WHERE prompt_key = ?', [$key]);
    }

    public function testPageListsPromptsAndOffersResetOnlyWithFile(): void
    {
        $crawler = $this->client->request('GET', '/settings/prompts?tenant=demo');

        self::assertResponseIsSuccessful();
        self::assertSame('alt', trim($crawler->filter('#prompt-house_style textarea')->text()));
        self::assertStringContainsString('Von Datei zurücksetzen', $crawler->filter('#prompt-house_style')->text());
        self::assertStringNotContainsString('Von Datei zurücksetzen', $crawler->filter('#prompt-zz_ohne_datei')->text());
        self::assertStringContainsString('Sonstige', $crawler->text());
    }

    public function testSaveStoresTheText(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/prompts?tenant=demo', ['_token' => $token, 'prompt_key' => 'house_style', 'body' => 'neu <b>fett</b>']);

        self::assertResponseRedirects();
        self::assertSame('neu <b>fett</b>', $this->body('house_style'));
    }

    public function testEmptyTextIsNotSaved(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/prompts?tenant=demo', ['_token' => $token, 'prompt_key' => 'house_style', 'body' => " \n "]);

        self::assertResponseRedirects();
        self::assertSame('alt', $this->body('house_style'));
    }

    public function testUnknownKeyIsNotFound(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/prompts?tenant=demo', ['_token' => $token, 'prompt_key' => 'gibt_es_nicht', 'body' => 'x']);

        self::assertResponseStatusCodeSame(404);
    }

    public function testResetCopiesTheFile(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/prompts/house_style/reset?tenant=demo', ['_token' => $token]);

        self::assertResponseRedirects();
        self::assertSame("# Rolle aus der Datei\n", $this->body('house_style'));
    }

    public function testResetWithoutFileIsNotFoundAndKeepsText(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/settings/prompts/zz_ohne_datei/reset?tenant=demo', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);
        self::assertSame('x', $this->body('zz_ohne_datei'));

        unlink($this->directory.'/house_style.txt');
        $this->client->request('POST', '/settings/prompts/house_style/reset?tenant=demo', ['_token' => $token]);
        self::assertResponseStatusCodeSame(404);
        self::assertSame('alt', $this->body('house_style'));
    }

    public function testReviewerGetsForbiddenEverywhere(): void
    {
        $token = $this->token();
        $this->loginAs('main_user');

        $this->client->request('GET', '/settings/prompts?tenant=demo');
        self::assertResponseStatusCodeSame(403);
        $this->client->request('POST', '/settings/prompts?tenant=demo', ['_token' => $token, 'prompt_key' => 'house_style', 'body' => 'x']);
        self::assertResponseStatusCodeSame(403);
        $this->client->request('POST', '/settings/prompts/house_style/reset?tenant=demo', ['_token' => $token]);
        self::assertResponseStatusCodeSame(403);
        self::assertSame('alt', $this->body('house_style'));
    }

    public function testWrongTokenIsRejected(): void
    {
        $this->client->request('POST', '/settings/prompts?tenant=demo', ['_token' => 'falsch', 'prompt_key' => 'house_style', 'body' => 'x']);

        self::assertResponseStatusCodeSame(403);
        self::assertSame('alt', $this->body('house_style'));
    }
}
