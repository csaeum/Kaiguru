<?php

declare(strict_types=1);

namespace App\Tests\Settings;

use App\Security\KaiguruUser;
use App\Settings\WikidataClient;
use App\Tests\Support\RecordedRequests;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Begriffs-Kontext und Wikidata-Zuordnung gegen das echte Schema, Wikidata antwortet aus dem Mock.
 */
final class TermContextPageTest extends WebTestCase
{
    private KernelBrowser $client;
    private Connection $db;
    private RecordedRequests $http;

    protected function setUp(): void
    {
        $this->client = static::createClient();
        $this->client->disableReboot();
        $this->db = static::getContainer()->get(Connection::class);
        // PHPStan reads the dev container, this service only exists in the test environment.
        // @phpstan-ignore symfonyContainer.serviceNotFound
        $http = static::getContainer()->get(RecordedRequests::class);
        \assert($http instanceof RecordedRequests);
        $this->http = $http;
        $this->db->beginTransaction();
        $this->db->executeStatement("INSERT INTO shared.tenants (slug, display_name) VALUES ('demo', 'P') ON CONFLICT DO NOTHING");
        $this->db->executeStatement("DELETE FROM demo_cf.cf_term_context WHERE term LIKE 'zz-%'");
        $this->db->executeStatement("INSERT INTO demo_cf.cf_term_context (term, context, facts) VALUES ('zz-stahl', 'Material', 'Handtext')");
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
        return (string) $this->client->request('GET', '/settings/term-context?tenant=demo')->filter('input[name=_token]')->attr('value');
    }

    /**
     * @param array<string, string> $fields
     */
    private function post(string $path, array $fields, ?string $token = null): void
    {
        $this->client->request('POST', $path.'?tenant=demo', $fields + ['_token' => $token ?? $this->token()]);
    }

    /**
     * @return array<string, mixed>
     */
    private function row(): array
    {
        /** @var array<string, mixed> $row */
        $row = $this->db->fetchAssociative("SELECT *, glossary_urls::text AS gu FROM demo_cf.cf_term_context WHERE term = 'zz-stahl'");

        return $row;
    }

    private function entityJson(): string
    {
        return (string) json_encode(['entities' => ['Q42' => [
            'labels' => ['de' => ['language' => 'de', 'value' => 'Stahl'], 'en' => ['language' => 'en', 'value' => 'ceramic']],
            'descriptions' => ['de' => ['language' => 'de', 'value' => 'gegerbte Tierhaut']],
            'claims' => ['P227' => [['mainsnak' => ['datavalue' => ['value' => '4034750-2']]]]],
            'sitelinks' => ['dewiki' => ['title' => 'Stahl (Material)'], 'enwiki' => ['title' => 'Ceramic']],
        ]]]);
    }

    public function testPageListsTermAndSearchShowsHits(): void
    {
        $this->http->routes['wbsearchentities'] = [200, '{"search":[{"id":"Q42","label":"Stahl","description":"Material"},{"id":"evil","label":"x"}]}'];
        $page = $this->client->request('GET', '/settings/term-context?tenant=demo&wikidata_term=zz-stahl&wikidata_query=Stahl');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('zz-stahl', $page->text());
        self::assertStringContainsString('Q42', $page->text());
        self::assertStringNotContainsString('evil', $page->text());
    }

    public function testSearchErrorIsShownInsteadOfFailing(): void
    {
        $this->http->routes['wbsearchentities'] = [503, 'x'];
        $this->client->request('GET', '/settings/term-context?tenant=demo&wikidata_term=zz-stahl&wikidata_query=Stahl');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('nicht erreichbar', (string) $this->client->getResponse()->getContent());
    }

    public function testSaveCreatesTermWithSynonymsAndKeepsWikidata(): void
    {
        $this->db->executeStatement("UPDATE demo_cf.cf_term_context SET wikidata_id = 'Q1' WHERE term = 'zz-stahl'");
        $this->post('/settings/term-context', ['term' => 'zz-stahl', 'context' => 'Neu', 'synonyms' => "a\n\n a \nb", 'facts' => '', 'source_url' => '', 'source_label' => '']);

        self::assertResponseRedirects();
        $row = $this->row();
        self::assertSame('Neu', $row['context']);
        self::assertNull($row['facts']);
        self::assertSame('Q1', $row['wikidata_id']);
        self::assertSame('{a,b}', $row['synonyms']);
    }

    public function testSaveRejectsMissingContextAndBadUrl(): void
    {
        $this->post('/settings/term-context', ['term' => 'zz-x', 'context' => '']);
        self::assertResponseStatusCodeSame(400);
        $this->post('/settings/term-context', ['term' => 'zz-x', 'context' => 'a', 'source_url' => 'javascript:alert(1)']);
        self::assertResponseStatusCodeSame(400);
    }

    public function testGlossaryUrlsAreSavedWithoutEmptyOnes(): void
    {
        $this->post('/settings/term-context/glossary-urls', ['term' => 'zz-stahl', 'url_de_DE' => 'https://a.test/g', 'url_de_AT' => '', 'url_de_CH' => '', 'url_en_INT' => '']);

        self::assertSame('{"de-DE": "https://a.test/g"}', $this->row()['gu']);
        $this->post('/settings/term-context/glossary-urls', ['term' => 'zz-stahl', 'url_de_DE' => 'ftp://a.test']);
        self::assertResponseStatusCodeSame(400);
        $this->post('/settings/term-context/glossary-urls', ['term' => 'zz-nix']);
        self::assertResponseStatusCodeSame(404);
    }

    public function testConfirmStepShowsEntityAndSummary(): void
    {
        $this->http->routes['Special:EntityData'] = [200, $this->entityJson()];
        $this->http->routes['page/summary'] = [200, '{"extract":"Stahl ist haltbar."}'];
        $page = $this->client->request('GET', '/settings/term-context/wikidata-confirm?tenant=demo&term=zz-stahl&qid=Q42');

        self::assertResponseIsSuccessful();
        self::assertStringContainsString('4034750-2', $page->text());
        self::assertStringContainsString('ceramic', $page->text());
        self::assertSame('https://en.wikipedia.org/wiki/Ceramic', $page->filter('input[name=wikipedia_url_en]')->attr('value'));
        self::assertSame('ceramic', $page->filter('input[name=wikidata_label_en]')->attr('value'));
        self::assertStringContainsString('Stahl ist haltbar.', (string) $this->client->getResponse()->getContent());
        $urls = array_column($this->http->requests, 'url');
        self::assertContains('https://de.wikipedia.org/api/rest_v1/page/summary/Stahl_%28Material%29', $urls);
    }

    public function testConfirmRejectsInvalidQidAndShowsMissingEntity(): void
    {
        $this->client->request('GET', '/settings/term-context/wikidata-confirm?tenant=demo&term=zz-stahl&qid=../x');
        self::assertResponseStatusCodeSame(400);

        $this->http->routes['Special:EntityData'] = [404, 'x'];
        $this->client->request('GET', '/settings/term-context/wikidata-confirm?tenant=demo&term=zz-stahl&qid=Q999');
        self::assertResponseIsSuccessful();
        self::assertStringContainsString('konnte nicht geladen werden', (string) $this->client->getResponse()->getContent());
    }

    public function testSetStoresLinkAndNeverOverwritesFacts(): void
    {
        $this->post('/settings/term-context/wikidata-set', ['term' => 'zz-stahl', 'qid' => 'Q42', 'wikidata_label' => 'Stahl', 'gnd_id' => '4034750-2', 'wikipedia_url' => 'https://de.wikipedia.org/wiki/Stahl', 'wikipedia_summary' => 'Vorschlag', 'wikidata_label_en' => 'ceramic', 'wikipedia_url_en' => 'https://en.wikipedia.org/wiki/Ceramic']);

        $row = $this->row();
        self::assertSame('Q42', $row['wikidata_id']);
        self::assertSame('ceramic', $row['wikidata_label_en']);
        self::assertSame('https://en.wikipedia.org/wiki/Ceramic', $row['wikipedia_url_en']);
        self::assertSame('4034750-2', $row['gnd_id']);
        self::assertSame('Handtext', $row['facts']);
    }

    public function testSetFillsEmptyFactsAndRejectsBadInput(): void
    {
        $this->db->executeStatement("UPDATE demo_cf.cf_term_context SET facts = NULL WHERE term = 'zz-stahl'");
        $this->post('/settings/term-context/wikidata-set', ['term' => 'zz-stahl', 'qid' => 'Q42', 'wikipedia_summary' => 'Vorschlag']);
        self::assertSame('Vorschlag', $this->row()['facts']);

        $this->post('/settings/term-context/wikidata-set', ['term' => 'zz-stahl', 'qid' => 'Q42x']);
        self::assertResponseStatusCodeSame(400);
        $this->post('/settings/term-context/wikidata-set', ['term' => 'zz-stahl', 'qid' => 'Q42', 'wikipedia_url' => 'javascript:x']);
        self::assertResponseStatusCodeSame(400);
        $this->post('/settings/term-context/wikidata-set', ['term' => 'zz-stahl', 'qid' => 'Q42', 'wikipedia_url_en' => 'javascript:x']);
        self::assertResponseStatusCodeSame(400);
        $this->post('/settings/term-context/wikidata-set', ['term' => 'zz-nix', 'qid' => 'Q42']);
        self::assertResponseStatusCodeSame(404);
    }

    public function testClearAndDelete(): void
    {
        $this->db->executeStatement("UPDATE demo_cf.cf_term_context SET wikidata_id = 'Q1', wikidata_label = 'x', wikidata_label_en = 'y', wikipedia_url_en = 'https://en.wikipedia.org/wiki/Y', gnd_id = 'g' WHERE term = 'zz-stahl'");
        $this->post('/settings/term-context/wikidata-clear', ['term' => 'zz-stahl']);
        $row = $this->row();
        self::assertNull($row['wikidata_id']);
        self::assertNull($row['wikidata_label_en']);
        self::assertNull($row['wikipedia_url_en']);
        self::assertSame('Handtext', $row['facts']);

        $this->post('/settings/term-context/delete', ['term' => 'zz-stahl']);
        self::assertSame(0, (int) $this->db->fetchOne("SELECT count(*) FROM demo_cf.cf_term_context WHERE term = 'zz-stahl'"));
        $this->post('/settings/term-context/delete', ['term' => 'zz-stahl']);
        self::assertResponseStatusCodeSame(404);
    }

    public function testReviewerAndWrongTokenAreRefused(): void
    {
        $this->post('/settings/term-context/delete', ['term' => 'zz-stahl'], 'falsch');
        self::assertResponseStatusCodeSame(403);

        $this->loginAs('main_user');
        $this->client->request('GET', '/settings/term-context?tenant=demo');
        self::assertResponseStatusCodeSame(403);
        $this->client->request('GET', '/settings/term-context/wikidata-confirm?tenant=demo&term=a&qid=Q1');
        self::assertResponseStatusCodeSame(403);
    }

    public function testQidValidation(): void
    {
        self::assertTrue(WikidataClient::isQid('Q42'));
        self::assertFalse(WikidataClient::isQid('Q0'));
        self::assertFalse(WikidataClient::isQid('q42'));
        self::assertFalse(WikidataClient::isQid("Q42\n"));
    }
}
