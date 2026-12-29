<?php

declare(strict_types=1);

namespace App\Tests\Competitor;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Konkurrenten übernehmen und verwerfen gegen das echte Schema.
 */
final class CompetitorPagesTest extends WebTestCase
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
        $this->db->executeStatement('DELETE FROM demo.dataforseo_competitor_sources');
        $this->loginAs('project_admin');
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

    private function add(string $domain, string $channel, string $status, int $limit = 0, string $createdAt = 'now()'): int
    {
        return (int) $this->db->fetchOne(
            "INSERT INTO demo.dataforseo_competitor_sources
                 (sales_channel, competitor, base_url, keyword_limit, source, status, status_changed_at, created_at, intersections, shared_etv, own_shared_etv)
             VALUES (?, ?, ?, ?, 'dataforseo_auto', ?, now() - interval '1 day', {$createdAt}, 42, 120.5, 30)
             RETURNING id",
            [$channel, $domain, 'https://'.$domain, $limit, $status],
        );
    }

    /**
     * @return array<string, mixed>
     */
    private function row(int $id): array
    {
        $row = $this->db->fetchAssociative('SELECT status, keyword_limit FROM demo.dataforseo_competitor_sources WHERE id = ?', [$id]);
        self::assertIsArray($row);

        return $row;
    }

    private function rowCount(?int $id = null): int
    {
        return (int) $this->db->fetchOne('SELECT count(*) FROM demo.dataforseo_competitor_sources WHERE ?::bigint IS NULL OR id = ?::bigint', [$id, $id]);
    }

    private function click(int $id, string $label): void
    {
        $crawler = $this->client->request('GET', '/competitors?status='.$this->row($id)['status']);
        $form = $crawler->filter('#competitor-'.$id)->selectButton($label)->form();
        $this->client->submit($form);
    }

    public function testListShowsOnlyTheChosenStatusAndMarketAndMarksNewCandidates(): void
    {
        $this->add('alt.test', 'de', 'candidate', 0, "now() - interval '3 days'");
        $this->add('neu.test', 'de', 'candidate');
        $this->add('at.test', 'at', 'candidate');
        $this->add('dabei.test', 'de', 'confirmed', 20);

        $crawler = $this->client->request('GET', '/competitors?sales_channel=de');

        self::assertResponseIsSuccessful();
        $text = $crawler->filter('table')->text();
        self::assertStringContainsString('alt.test', $text);
        self::assertStringContainsString('neu.test', $text);
        self::assertStringNotContainsString('at.test', $text);
        self::assertStringNotContainsString('dabei.test', $text);
        self::assertStringContainsString('Kandidaten (2)', $crawler->filter('main')->text());
        // Only the candidate created after the last human decision counts as new.
        $badges = $crawler->filter('tbody tr')->each(static fn ($tr): array => [
            explode(' ', trim($tr->filter('td')->first()->text()))[0],
            $tr->filter('span')->reduce(static fn ($s): bool => 'neu' === trim($s->text()))->count(),
        ]);
        self::assertEqualsCanonicalizing([['neu.test', 1], ['alt.test', 0]], $badges);
    }

    public function testConfirmSetsTheDefaultLimitAndRejectStopsTheQueries(): void
    {
        $candidate = $this->add('kandidat.test', 'de', 'candidate');
        $confirmed = $this->add('bestehend.test', 'de', 'confirmed', 50);

        $this->click($candidate, 'Übernehmen');
        self::assertResponseRedirects();
        self::assertSame(['status' => 'confirmed', 'keyword_limit' => 20], $this->row($candidate));

        // Moving a confirmed competitor back stops its weekly queries as well.
        $this->click($confirmed, 'Zurückstellen');
        self::assertSame(['status' => 'candidate', 'keyword_limit' => 0], $this->row($confirmed));

        $this->click($candidate, 'Verwerfen');
        self::assertSame(['status' => 'rejected', 'keyword_limit' => 0], $this->row($candidate));

        $this->click($candidate, 'Zurückholen');
        self::assertSame('candidate', $this->row($candidate)['status']);
    }

    public function testOnlyAdminsMayUseThePage(): void
    {
        $id = $this->add('kandidat.test', 'de', 'candidate');
        $this->loginAs('main_user');

        $this->client->request('GET', '/competitors');
        self::assertResponseStatusCodeSame(403);

        $this->client->request('POST', '/competitors/'.$id.'/status', ['status' => 'confirmed', '_token' => 'x']);
        self::assertResponseStatusCodeSame(403);
        self::assertSame('candidate', $this->row($id)['status']);
    }

    public function testRefusesBadTokenUnknownStatusAndUnknownId(): void
    {
        $id = $this->add('kandidat.test', 'de', 'candidate');
        $token = (string) $this->client->request('GET', '/competitors')->filter('#competitor-'.$id.' input[name=_token]')->attr('value');

        $this->client->request('POST', '/competitors/'.$id.'/status', ['status' => 'confirmed', '_token' => 'falsch']);
        self::assertResponseStatusCodeSame(403);

        $this->client->request('POST', '/competitors/'.$id.'/status', ['status' => 'irgendwas', '_token' => $token]);
        self::assertResponseStatusCodeSame(400);

        $this->client->request('POST', '/competitors/999999999/status', ['status' => 'confirmed', '_token' => $token]);
        self::assertResponseStatusCodeSame(404);

        self::assertSame('candidate', $this->row($id)['status']);
    }

    public function testConfirmedCompetitorShowsLimitFormAndSavesANewLimit(): void
    {
        $id = $this->add('limit.test', 'de', 'confirmed', 20);

        $crawler = $this->client->request('GET', '/competitors?status=confirmed');
        $form = $crawler->filter('#competitor-'.$id)->selectButton('Speichern')->form(['keyword_limit' => '75']);
        $this->client->submit($form);

        self::assertResponseRedirects();
        self::assertSame(75, $this->row($id)['keyword_limit']);

    }

    public function testLimitOutsideTheRangeIsRefusedAndKeepsTheOldValue(): void
    {
        $id = $this->add('limit2.test', 'de', 'confirmed', 20);

        $crawler = $this->client->request('GET', '/competitors?status=confirmed');
        $form = $crawler->filter('#competitor-'.$id)->selectButton('Speichern')->form(['keyword_limit' => '5000']);
        $this->client->submit($form);

        self::assertSame(20, $this->row($id)['keyword_limit']);
    }

    public function testDeleteRemovesTheRow(): void
    {
        $id = $this->add('weg.test', 'de', 'confirmed', 20);

        $crawler = $this->client->request('GET', '/competitors?status=confirmed');
        $this->client->submit($crawler->filter('#competitor-'.$id)->selectButton('Löschen')->form());

        self::assertSame(0, $this->rowCount($id));
    }

    public function testCreatingByHandAddsOneRowPerMarketAsConfirmed(): void
    {
        $crawler = $this->client->request('GET', '/competitors?status=confirmed');
        $form = $crawler->selectButton('Anlegen')->form([
            'competitor' => 'Stahlbedarf',
            'base_url' => 'https://www.stahlbedarf.test',
            'keyword_limit' => '30',
        ]);
        $values = $form->getPhpValues();
        $values['sales_channel'] = ['de', 'at'];
        $this->client->request('POST', $form->getUri(), $values);

        $rows = $this->db->fetchAllAssociative("SELECT sales_channel, status, keyword_limit, source, active FROM demo.dataforseo_competitor_sources WHERE base_url = 'https://www.stahlbedarf.test' ORDER BY sales_channel");
        self::assertSame(['at', 'de'], array_column($rows, 'sales_channel'));
        self::assertSame(['confirmed', 'confirmed'], array_column($rows, 'status'));
        self::assertSame([30, 30], array_column($rows, 'keyword_limit'));
        self::assertSame(['manual', 'manual'], array_column($rows, 'source'));
    }

    public function testCreatingTakesBackARejectedEntry(): void
    {
        $this->add('zurueck.test', 'de', 'rejected');

        $crawler = $this->client->request('GET', '/competitors?status=confirmed');
        $this->client->submit($crawler->selectButton('Anlegen')->form(['base_url' => 'https://zurueck.test', 'keyword_limit' => '10']));

        $row = $this->db->fetchAssociative("SELECT status, keyword_limit FROM demo.dataforseo_competitor_sources WHERE base_url = 'https://zurueck.test'");
        self::assertSame(['status' => 'confirmed', 'keyword_limit' => 10], $row);
    }

    public function testCreatingRefusesBadDomainAndNoMarket(): void
    {
        $crawler = $this->client->request('GET', '/competitors?status=confirmed');
        $this->client->submit($crawler->selectButton('Anlegen')->form(['base_url' => 'kein-schema.test', 'keyword_limit' => '10']));
        self::assertSame(0, $this->rowCount());

        $form = $this->client->request('GET', '/competitors?status=confirmed')->selectButton('Anlegen')->form(['base_url' => 'https://ok.test', 'keyword_limit' => '10']);
        $values = $form->getPhpValues();
        unset($values['sales_channel']);
        $this->client->request('POST', $form->getUri(), $values);
        self::assertSame([], $this->db->fetchAllAssociative("SELECT id FROM demo.dataforseo_competitor_sources WHERE base_url = 'https://ok.test'"));
    }
}
