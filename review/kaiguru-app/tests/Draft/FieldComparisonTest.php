<?php

declare(strict_types=1);

namespace App\Tests\Draft;

use App\Draft\FieldComparison;
use PHPUnit\Framework\TestCase;

/**
 * Zuordnung von Vorher und Entwurf ohne Datenbank.
 */
final class FieldComparisonTest extends TestCase
{
    /**
     * @param array<mixed>|null    $map
     * @param array<string, mixed> $overrides
     *
     * @return array<string, mixed>
     */
    private function template(string $key, string $format, string $storeAs, ?array $map, array $overrides = []): array
    {
        return $overrides + [
            'id' => 1,
            'field_key' => $key,
            'label' => null,
            'format' => $format,
            'store_as' => $storeAs,
            'active' => true,
            'protected' => false,
            'target_kind' => null,
            'shopware_target' => null,
            'target_map' => null === $map ? null : json_encode($map, \JSON_THROW_ON_ERROR),
        ];
    }

    /**
     * @param array<string, mixed>      $template
     * @param array<mixed>              $fields
     * @param array<mixed>              $slots
     * @param array<string, mixed>|null $draft
     *
     * @return array<string, mixed>
     */
    private function row(array $template, array $fields = [], array $slots = [], ?array $draft = ['extra' => [], 'target_keywords' => null]): array
    {
        return FieldComparison::build([$template], $fields, $slots, $draft)[0];
    }

    public function testNativeFieldComparesWithItsColumn(): void
    {
        $row = $this->row($this->template('meta_title', 'plaintext', 'meta_title', ['kind' => 'native', 'field' => 'metaTitle']), ['metaTitle' => 'Alt'], [], ['meta_title' => 'Neu', 'extra' => []]);

        self::assertSame(['Alt', 'Neu', true, true, 'Neu', false], [$row['old'], $row['new'], $row['changed'], $row['editable'], $row['edit_value'], $row['draft_only']]);
    }

    public function testEqualValuesAreUnchanged(): void
    {
        $row = $this->row($this->template('meta_title', 'plaintext', 'meta_title', ['kind' => 'native', 'field' => 'metaTitle']), ['metaTitle' => 'Gleich'], [], ['meta_title' => 'Gleich', 'extra' => []]);

        self::assertFalse($row['changed']);
    }

    public function testPipeListSplitsTheShopValueOnly(): void
    {
        $row = $this->row(
            $this->template('highlights', 'pipe_list', 'extra', ['kind' => 'customfield', 'text' => 'cf_h']),
            ['customFields' => ['cf_h' => 'a | b']],
            [],
            ['extra' => ['highlights' => ['a', 'b']], 'target_keywords' => null],
        );

        self::assertSame(['a', 'b'], $row['old']);
        self::assertFalse($row['changed']);
        self::assertSame('a | b', $row['edit_value']);
        self::assertTrue($row['editable']);
    }

    public function testFaqNormalisesBothNamingSchemesAndStaysReadOnly(): void
    {
        $row = $this->row(
            $this->template('faq', 'faq', 'extra', ['kind' => 'customfield_faq', 'items' => [['frage' => 'cf_q', 'antwort' => 'cf_a']]]),
            ['customFields' => ['cf_q' => 'F', 'cf_a' => 'A']],
            [],
            ['extra' => ['faq' => [['q' => 'F', 'a' => 'A']]], 'target_keywords' => null],
        );

        self::assertSame(['F → A'], $row['old']);
        self::assertSame(['F → A'], $row['new']);
        self::assertFalse($row['changed']);
        self::assertFalse($row['editable']);
    }

    public function testEditorSlotFallsBackToTheTarget(): void
    {
        $row = $this->row($this->template('body', 'html', 'body', null, ['target_kind' => 'editor_slot', 'shopware_target' => 'cms_slot:s1']), [], ['s1' => '<p>Alt</p>'], ['body' => null, 'extra' => []]);

        self::assertSame('<p>Alt</p>', $row['old']);
    }

    public function testKeywordsUseTheirColumn(): void
    {
        $row = $this->row($this->template('keywords', 'keywords', 'keywords', ['kind' => 'draft_only']), [], [], ['target_keywords' => ['a', 'b'], 'extra' => []]);

        self::assertSame(['a', 'b'], $row['new']);
        self::assertSame('a, b', $row['edit_value']);
        self::assertTrue($row['draft_only']);
        self::assertTrue($row['editable']);
    }

    public function testGeneratedAndStructuredValuesAreNotEditableButVisible(): void
    {
        $terms = $this->row($this->template('terms', 'plaintext', 'defined_terms_json', ['kind' => 'customfield', 'text' => 't']), [], [], ['extra' => ['terms' => '[{"a":1}]'], 'target_keywords' => null]);
        self::assertSame('[{"a":1}]', $terms['new']);
        self::assertFalse($terms['editable']);

        $links = $this->row($this->template('internal_links', 'links', 'extra', ['kind' => 'draft_only']), [], [], ['extra' => ['internal_links' => [['url' => 'https://a.test', 'anchor' => 'A']]], 'target_keywords' => null]);
        self::assertSame(['{"url":"https://a.test","anchor":"A"}'], $links['new']);
        self::assertFalse($links['editable']);
        self::assertSame('', $links['edit_value']);
    }

    public function testProtectedOrMissingDraftIsNotEditable(): void
    {
        self::assertFalse($this->row($this->template('x', 'plaintext', 'extra', null, ['protected' => true]))['editable']);
        self::assertFalse($this->row($this->template('x', 'plaintext', 'extra', null), draft: null)['editable']);
    }

    public function testParse(): void
    {
        self::assertSame(['a', 'b'], FieldComparison::parse(['store_as' => 'keywords', 'format' => 'keywords'], ' a, ,b '));
        self::assertSame(['a', 'b'], FieldComparison::parse(['store_as' => 'extra', 'format' => 'pipe_list'], 'a | b'));
        self::assertNull(FieldComparison::parse(['store_as' => 'body', 'format' => 'html'], ''));
        self::assertSame('<p>x</p>', FieldComparison::parse(['store_as' => 'body', 'format' => 'html'], '<p>x</p>'));
    }
}
