<?php

declare(strict_types=1);

namespace App\Tests\Settings;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\ParameterType;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Feldsteuerung gegen das echte Schema: Schalter, Anweisung, Sperrliste, Rechte.
 */
final class FieldControlPageTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;
    private int $fieldId;
    private int $protectedId;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->db->executeStatement("DELETE FROM demo_cf.field_templates WHERE erlebniswelt = 'zz-test'");
        $this->fieldId = $this->insertField('zz_normal', false);
        $this->protectedId = $this->insertField('zz_gesperrt', true);
        $this->loginAs('admin');
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function insertField(string $key, bool $protected): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.field_templates (content_type, erlebniswelt, field_key, label, instruction, format, store_as, active, protected)
             VALUES ('category', 'zz-test', ?, ?, '', 'plaintext', 'extra', true, ?) RETURNING id",
            [$key, $key, $protected],
            [ParameterType::STRING, ParameterType::STRING, ParameterType::BOOLEAN],
        );
    }

    private function loginAs(string $role): void
    {
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], [$role]));
    }

    private function token(): string
    {
        return (string) $this->client->request('GET', '/admin/fields?tenant=demo')->filter('input[name=_token]')->attr('value');
    }

    private function active(int $id): bool
    {
        return (bool) $this->db->fetchOne('SELECT active FROM demo_cf.field_templates WHERE id = ?', [$id]);
    }

    public function testPageListsFieldsButHidesProtectedOnes(): void
    {
        $crawler = $this->client->request('GET', '/admin/fields?tenant=demo&ew=zz-test');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('zz_normal', $crawler->text());
        self::assertStringNotContainsString('zz_gesperrt', $crawler->filter('section')->first()->text());
    }

    public function testToggleSwitchesTheFieldOff(): void
    {
        $token = $this->token();
        $this->client->request('POST', \sprintf('/fields/%d/toggle?tenant=demo', $this->fieldId), ['_token' => $token, 'active' => '', 'ew' => 'zz-test']);

        self::assertResponseRedirects();
        self::assertFalse($this->active($this->fieldId));
    }

    public function testProtectedFieldCanNeverBeSwitched(): void
    {
        $this->db->executeStatement('UPDATE demo_cf.field_templates SET active = false WHERE id = ?', [$this->protectedId]);
        $token = $this->token();
        $this->client->request('POST', \sprintf('/fields/%d/toggle?tenant=demo', $this->protectedId), ['_token' => $token, 'active' => '1']);

        self::assertFalse($this->active($this->protectedId));
    }

    public function testReviewerMaySwitchFromTheTaskPageButNotOpenTheAdminPage(): void
    {
        $token = $this->token();
        $this->loginAs('main_user');

        $this->client->request('GET', '/admin/fields?tenant=demo');
        self::assertResponseStatusCodeSame(403);

        $this->client->request('POST', \sprintf('/fields/%d/toggle?tenant=demo', $this->fieldId), ['_token' => $token, 'active' => '', 'next' => '/tasks/1?tenant=demo']);
        self::assertResponseRedirects('/tasks/1?tenant=demo');
        self::assertFalse($this->active($this->fieldId));
    }

    public function testExternalRedirectTargetIsIgnored(): void
    {
        $token = $this->token();
        foreach (['https://evil.example/', '//evil.example/', '/\\evil.example'] as $next) {
            $this->client->request('POST', \sprintf('/fields/%d/toggle?tenant=demo', $this->fieldId), ['_token' => $token, 'active' => '1', 'next' => $next]);
            self::assertResponseRedirects();
            self::assertStringStartsWith('/admin/fields', (string) $this->client->getResponse()->headers->get('Location'));
        }
    }

    public function testInstructionIsSavedAndEmptyClearsItWithoutNull(): void
    {
        $token = $this->token();
        $this->client->request('POST', \sprintf('/admin/fields/%d/instruction?tenant=demo', $this->fieldId), ['_token' => $token, 'instruction' => '  Kurz halten.  ']);
        self::assertSame('Kurz halten.', $this->db->fetchOne('SELECT instruction FROM demo_cf.field_templates WHERE id = ?', [$this->fieldId]));

        $this->client->request('POST', \sprintf('/admin/fields/%d/instruction?tenant=demo', $this->fieldId), ['_token' => $token, 'instruction' => '']);
        self::assertSame('', $this->db->fetchOne('SELECT instruction FROM demo_cf.field_templates WHERE id = ?', [$this->fieldId]));
    }

    public function testBlocklistAddToggleAndDelete(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/admin/blocklist/add?tenant=demo', ['_token' => $token, 'pattern' => '%zz-sperre%', 'match_on' => 'field_key', 'reason' => 'Test']);
        $id = (int) $this->db->fetchOne("SELECT id FROM demo_cf.field_blocklist WHERE pattern = '%zz-sperre%'");
        self::assertGreaterThan(0, $id);

        $this->client->request('POST', \sprintf('/admin/blocklist/%d/toggle?tenant=demo', $id), ['_token' => $token, 'active' => '']);
        self::assertFalse((bool) $this->db->fetchOne('SELECT active FROM demo_cf.field_blocklist WHERE id = ?', [$id]));

        // Adding the same pattern again reactivates it instead of failing on the unique key.
        $this->client->request('POST', '/admin/blocklist/add?tenant=demo', ['_token' => $token, 'pattern' => '%zz-sperre%', 'match_on' => 'field_key', 'reason' => 'Neu']);
        self::assertTrue((bool) $this->db->fetchOne('SELECT active FROM demo_cf.field_blocklist WHERE id = ?', [$id]));

        $this->client->request('POST', \sprintf('/admin/blocklist/%d/delete?tenant=demo', $id), ['_token' => $token]);
        self::assertSame(0, (int) $this->db->fetchOne('SELECT count(*) FROM demo_cf.field_blocklist WHERE id = ?', [$id]));
    }

    public function testNewBlockProtectsExistingFieldsImmediately(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/admin/blocklist/add?tenant=demo', ['_token' => $token, 'pattern' => '%ZZ_NORMAL%', 'match_on' => 'field_key']);

        self::assertFalse($this->active($this->fieldId));
        self::assertTrue((bool) $this->db->fetchOne('SELECT protected FROM demo_cf.field_templates WHERE id = ?', [$this->fieldId]));
    }

    public function testDeactivatedBlockDoesNotProtect(): void
    {
        $token = $this->token();
        $this->db->executeStatement("INSERT INTO demo_cf.field_blocklist (pattern, match_on, active) VALUES ('%zz_normal%', 'field_key', false)");

        $this->client->request('POST', '/admin/blocklist/add?tenant=demo', ['_token' => $token, 'pattern' => '%anderes%', 'match_on' => 'field_key']);

        self::assertTrue($this->active($this->fieldId));
    }

    public function testBlocklistRejectsEmptyPatternAndUnknownKind(): void
    {
        $token = $this->token();
        $this->client->request('POST', '/admin/blocklist/add?tenant=demo', ['_token' => $token, 'pattern' => '  ', 'match_on' => 'field_key']);
        self::assertResponseStatusCodeSame(400);

        $this->client->request('POST', '/admin/blocklist/add?tenant=demo', ['_token' => $token, 'pattern' => 'x', 'match_on' => 'evil']);
        self::assertResponseStatusCodeSame(400);
    }

    public function testWrongTokenIsRejected(): void
    {
        $this->client->request('POST', \sprintf('/fields/%d/toggle?tenant=demo', $this->fieldId), ['_token' => 'falsch', 'active' => '']);

        self::assertResponseStatusCodeSame(403);
        self::assertTrue($this->active($this->fieldId));
    }

    public function testReviewerCannotChangeInstructionOrBlocklist(): void
    {
        $token = $this->token();
        $this->loginAs('main_user');

        $this->client->request('POST', \sprintf('/admin/fields/%d/instruction?tenant=demo', $this->fieldId), ['_token' => $token, 'instruction' => 'x']);
        self::assertResponseStatusCodeSame(403);
        $this->client->request('POST', '/admin/blocklist/add?tenant=demo', ['_token' => $token, 'pattern' => 'x']);
        self::assertResponseStatusCodeSame(403);
    }
}
