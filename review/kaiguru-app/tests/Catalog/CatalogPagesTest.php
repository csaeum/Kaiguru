<?php

declare(strict_types=1);

namespace App\Tests\Catalog;

use App\Security\KaiguruUser;
use Doctrine\DBAL\Connection;
use Symfony\Bundle\FrameworkBundle\KernelBrowser;
use Symfony\Bundle\FrameworkBundle\Test\WebTestCase;

/**
 * Produkt- und Kategoriepflege gegen das echte Schema.
 */
final class CatalogPagesTest extends WebTestCase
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
        $this->client->loginUser(new KaiguruUser('1', 'Test', 'test@example.test', null, ['demo'], ['main_user']));
        foreach (['de' => 'Walstahl', 'at' => 'Walstahl AT'] as $channel => $name) {
            $this->db->executeStatement(
                'INSERT INTO demo.shopware_products (sales_channel, product_id, product_number, name, active, price_gross, stock, updated_at) VALUES (?, ?, ?, ?, true, 12.5, 3, now())',
                [$channel, 'test-p1', 'A-1', $name],
            );
            $this->db->executeStatement(
                'INSERT INTO demo.shopware_categories (sales_channel, category_id, name, url, active, updated_at) VALUES (?, ?, ?, ?, true, now())',
                [$channel, 'test-c1', 'Stahl '.$channel, 'https://shop.test/k/'.$channel],
            );
        }
        $this->db->executeStatement(
            "INSERT INTO demo.shopware_pages (sales_channel, page_product_id, url) VALUES ('de', 'test-p1', 'https://shop.test/p/1')",
        );
    }

    protected function tearDown(): void
    {
        $this->db->rollBack();
        parent::tearDown();
    }

    private function token(): string
    {
        return (string) $this->client->request('GET', '/products/test-p1')->filter('#competitor-urls input[name=_token]')->attr('value');
    }

    /**
     * @return array<string, mixed>|false
     */
    private function productData(string $channel = 'de'): array|false
    {
        return $this->db->fetchAssociative(
            'SELECT array_to_string(image_urls, \'|\') AS images, array_to_string(pdf_paths, \'|\') AS pdfs, notes, missing_data_hints FROM demo_cf.cf_product_data WHERE product_id = ? AND sales_channel = ?',
            ['test-p1', $channel],
        );
    }

    public function testProductListHasOneRowPerProductWithTheGermanValues(): void
    {
        $crawler = $this->client->request('GET', '/products');

        self::assertResponseIsSuccessful();
        $row = $crawler->filter('tr')->reduce(static fn ($node): bool => str_contains($node->text(), 'A-1'));
        self::assertCount(1, $row);
        self::assertStringContainsString('Walstahl', $row->text());
        self::assertStringNotContainsString('Walstahl AT', $row->text());
        self::assertStringContainsString('at, de', $row->text());
        self::assertStringContainsString('12,50 €', $row->text());
        self::assertStringContainsString('2 von 2', $row->text());
    }

    public function testNotEnrichedFilterKeepsPartlyMaintainedProducts(): void
    {
        foreach (['de', 'at'] as $i => $channel) {
            $this->db->executeStatement(
                "INSERT INTO demo_cf.cf_product_data (tenant, product_id, sales_channel, notes) VALUES ('demo', 'test-p1', ?, ?)",
                [$channel, 0 === $i ? 'x' : null],
            );
        }
        self::assertStringContainsString('A-1', $this->client->request('GET', '/products?not_enriched=1')->text());

        $this->db->executeStatement("UPDATE demo_cf.cf_product_data SET notes = 'y' WHERE product_id = 'test-p1'");
        self::assertStringNotContainsString('A-1', $this->client->request('GET', '/products?not_enriched=1')->text());
    }

    public function testProductSaveIsPerMarketAndUpdatesInPlace(): void
    {
        $form = $this->client->request('GET', '/products/test-p1?sales_channel=at')->selectButton('Speichern')->form();
        $this->client->submit($form, ['image_urls' => " https://a.test/1.jpg\r\n\r\nhttps://a.test/2.jpg ", 'pdf_paths' => '', 'notes' => ' Notiz ', 'missing_data_hints' => '']);

        self::assertResponseRedirects('/products/test-p1?tenant=demo&sales_channel=at');
        self::assertSame(['images' => 'https://a.test/1.jpg|https://a.test/2.jpg', 'pdfs' => '', 'notes' => 'Notiz', 'missing_data_hints' => null], $this->productData('at'));
        self::assertFalse($this->productData('de'));

        $crawler = $this->client->followRedirect();
        self::assertStringContainsString('https://a.test/2.jpg', $crawler->filter('textarea[name=image_urls]')->text());

        $this->client->submit($crawler->selectButton('Speichern')->form(), ['notes' => '']);
        self::assertNull(($this->productData('at') ?: [])['notes'] ?? null);
    }

    public function testProductSaveRefusals(): void
    {
        $token = $this->token();

        $this->client->request('POST', '/products/test-p1/save', ['_token' => 'falsch']);
        self::assertResponseStatusCodeSame(403);

        $this->client->request('POST', '/products/gibt-es-nicht/save', ['_token' => $token, 'sales_channel' => 'de', 'image_urls' => '', 'pdf_paths' => '', 'notes' => '', 'missing_data_hints' => '']);
        self::assertResponseStatusCodeSame(404);

        $this->client->request('POST', '/products/test-p1/save', ['_token' => $token, 'sales_channel' => 'xx', 'image_urls' => '', 'pdf_paths' => '', 'notes' => '', 'missing_data_hints' => '']);
        self::assertResponseStatusCodeSame(400);

        // A form that lost a field must not empty what is stored.
        $this->db->executeStatement("INSERT INTO demo_cf.cf_product_data (tenant, product_id, sales_channel, notes) VALUES ('demo', 'test-p1', 'de', 'bleibt')");
        $this->client->request('POST', '/products/test-p1/save', ['_token' => $token, 'sales_channel' => 'de', 'image_urls' => '']);
        self::assertResponseStatusCodeSame(400);
        self::assertSame('bleibt', ($this->productData() ?: [])['notes'] ?? null);

        $this->client->request('GET', '/products/test-p1?sales_channel=xx');
        self::assertResponseStatusCodeSame(400);
    }

    public function testCompetitorUrlsRespectMarketAndScheme(): void
    {
        $crawler = $this->client->request('GET', '/products/test-p1');
        $form = $crawler->filter('#competitor-urls')->selectButton('Hinzufügen')->form();

        $this->client->submit($form, ['url' => 'javascript:alert(1)']);
        self::assertSame(0, (int) $this->db->fetchOne("SELECT count(*) FROM demo_cf.cf_competitor_urls WHERE cms_id = 'test-p1'"));

        $this->client->submit($form, ['url' => 'https://de.test/', 'label' => 'nur DE']);
        $this->client->submit($form, ['url' => 'https://alle.test/', 'all_channels' => '1']);

        $de = $this->client->request('GET', '/products/test-p1');
        self::assertCount(2, $de->filter('[data-competitor-url]'));
        self::assertStringContainsString('nur DE', $de->filter('#competitor-urls')->text());

        $at = $this->client->request('GET', '/products/test-p1?sales_channel=at');
        self::assertCount(1, $at->filter('[data-competitor-url]'));
        self::assertStringContainsString('alle Märkte', $at->filter('#competitor-urls')->text());
    }

    public function testDeletingACompetitorUrlOnlyWorksOnItsOwnPage(): void
    {
        $id = (int) $this->db->fetchOne(
            "INSERT INTO demo_cf.cf_competitor_urls (tenant, cms_type, cms_id, url, sales_channel) VALUES ('demo', 'shopware_category', 'test-c1', 'https://k.test/', 'all') RETURNING id",
        );
        $token = $this->token();

        $this->client->request('POST', '/products/test-p1/competitor-urls/'.$id.'/delete', ['_token' => $token, 'sales_channel' => 'de']);
        self::assertSame(1, (int) $this->db->fetchOne('SELECT count(*) FROM demo_cf.cf_competitor_urls WHERE id = ?', [$id]));

        $this->client->request('POST', '/categories/test-c1/competitor-urls/'.$id.'/delete', ['_token' => $token, 'sales_channel' => 'de']);
        self::assertResponseRedirects('/categories/test-c1?tenant=demo&sales_channel=de');
        self::assertSame(0, (int) $this->db->fetchOne('SELECT count(*) FROM demo_cf.cf_competitor_urls WHERE id = ?', [$id]));
    }

    public function testCategoryListDetailAndSave(): void
    {
        $this->db->executeStatement(
            "INSERT INTO demo_cf.cf_competitor_urls (tenant, cms_type, cms_id, url, sales_channel) VALUES ('demo', 'shopware_category', 'test-c1', 'https://k.test/', 'all')",
        );

        $row = $this->client->request('GET', '/categories')->filter('tr')->reduce(static fn ($node): bool => str_contains($node->text(), 'Stahl de'));
        self::assertCount(1, $row);
        self::assertStringContainsString('at, de', $row->text());
        self::assertStringEndsWith('1', trim($row->text()));

        $form = $this->client->request('GET', '/categories/test-c1')->selectButton('Speichern')->form();
        $this->client->submit($form, ['missing_data_hints' => ' Filter fehlen ']);
        self::assertSame('Filter fehlen', $this->db->fetchOne("SELECT missing_data_hints FROM demo_cf.cf_category_data WHERE category_id = 'test-c1' AND sales_channel = 'de'"));

        $this->client->request('GET', '/categories/gibt-es-nicht');
        self::assertResponseStatusCodeSame(404);
    }

    public function testDatabaseUrlsAreLinkedOnlyWithASafeScheme(): void
    {
        $this->db->executeStatement("UPDATE demo.shopware_pages SET url = 'javascript:alert(1)' WHERE page_product_id = 'test-p1'");
        $this->db->executeStatement("UPDATE demo.shopware_categories SET url = 'javascript:alert(2)' WHERE category_id = 'test-c1'");

        self::assertCount(0, $this->client->request('GET', '/products/test-p1')->filter('a[href^="javascript"]'));
        self::assertCount(0, $this->client->request('GET', '/categories/test-c1')->filter('a[href^="javascript"]'));
    }
}
