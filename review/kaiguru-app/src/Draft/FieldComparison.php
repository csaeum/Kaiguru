<?php

declare(strict_types=1);

namespace App\Draft;

/**
 * Vorher und Entwurf je Feld. Vorher kommt aus dem Snapshot von Agent 1, der Entwurf aus content_drafts.
 */
final class FieldComparison
{
    private const CONTENT_TYPES = [
        'shopware_product' => 'product_page',
        'shopware_category' => 'category',
        'shopware_glossary' => 'category',
        'shopware_blog' => 'blog',
    ];

    public function __construct(private readonly DraftRepository $drafts)
    {
    }

    /**
     * @param array<string, mixed>      $task
     * @param array<string, mixed>|null $draft
     *
     * @return list<array<string, mixed>>
     */
    public function forTask(string $tenant, array $task, ?array $draft): array
    {
        $contentType = self::CONTENT_TYPES[$task['cms_type']] ?? null;
        if (null === $contentType) {
            return [];
        }

        $briefing = \is_string($task['briefing_data']) ? json_decode($task['briefing_data'], true, 512, \JSON_THROW_ON_ERROR) : [];
        $live = self::map(self::map($briefing)['live_content'] ?? null);

        return self::build(
            $this->drafts->fieldTemplates($tenant, $contentType, (string) ($task['erlebniswelt'] ?? '')),
            self::map($live['shopware_fields'] ?? null),
            self::map($live['shopware_editor_slots'] ?? null),
            $draft,
        );
    }

    /**
     * @param list<array<string, mixed>> $templates
     * @param array<mixed>               $fields
     * @param array<mixed>               $slots
     * @param array<string, mixed>|null  $draft
     *
     * @return list<array<string, mixed>>
     */
    public static function build(array $templates, array $fields, array $slots, ?array $draft): array
    {
        $rows = [];
        foreach ($templates as $template) {
            $map = \is_string($template['target_map']) ? self::map(json_decode($template['target_map'], true, 64, \JSON_THROW_ON_ERROR)) : [];
            $kind = $map['kind'] ?? $template['target_kind'];
            $format = (string) $template['format'];
            $storeAs = (string) $template['store_as'];
            $old = self::oldValue($kind, $map, $template, $fields, $slots);
            if ('pipe_list' === $format && \is_string($old)) {
                $old = self::split($old, '|');
            }
            $new = self::newValue($template, $draft);
            if ('faq' === $format && \is_array($new)) {
                $new = array_map(static fn (mixed $pair): array => self::pair(self::map($pair)['frage'] ?? self::map($pair)['q'] ?? null, self::map($pair)['antwort'] ?? self::map($pair)['a'] ?? null), array_values($new));
            }

            $rows[] = [
                'id' => $template['id'],
                'field_key' => $template['field_key'],
                'label' => $template['label'] ?? $template['field_key'],
                'format' => $format,
                'store_as' => $storeAs,
                'draft_only' => null === $kind || 'draft_only' === $kind,
                'protected' => (bool) $template['protected'],
                'active' => (bool) $template['active'],
                'old' => self::display($old),
                'new' => self::display($new),
                'edit_value' => self::editValue($storeAs, $format, $new),
                'editable' => null !== $draft && self::isEditable($template, $new),
                'changed' => ($old ?: null) !== ($new ?: null),
            ];
        }

        return $rows;
    }

    /**
     * Wandelt die Eingabe in den Wert, den Agent 5 erwartet. Leer bedeutet: im Entwurf kein Wert.
     *
     * @param array<string, mixed> $row
     *
     * @return string|list<string>|null
     */
    public static function parse(array $row, string $value): string|array|null
    {
        return match (true) {
            'keywords' === $row['store_as'] => self::split($value, ','),
            'pipe_list' === $row['format'] => self::split($value, '|'),
            '' === $value => null,
            default => $value,
        };
    }

    /**
     * Strukturierte Werte würden als Text ihre Form verlieren, generierte Werte entstehen ohnehin neu.
     *
     * @param array<string, mixed> $template
     */
    private static function isEditable(array $template, mixed $new): bool
    {
        if ($template['protected'] || 'faq' === $template['format'] || 'defined_terms_json' === $template['store_as']) {
            return false;
        }
        if (!\is_array($new)) {
            return null === $new || \is_scalar($new);
        }

        return ('keywords' === $template['store_as'] || 'pipe_list' === $template['format']) && array_is_list($new)
            && [] === array_filter($new, static fn (mixed $item): bool => !\is_string($item));
    }

    private static function editValue(string $storeAs, string $format, mixed $new): string
    {
        if (\is_array($new)) {
            return array_is_list($new) && [] === array_filter($new, static fn (mixed $item): bool => !\is_string($item))
                ? implode('keywords' === $storeAs ? ', ' : ' | ', $new)
                : '';
        }

        return \is_scalar($new) ? (string) $new : '';
    }

    /**
     * @param array<mixed>         $map
     * @param array<string, mixed> $template
     * @param array<mixed>         $fields
     * @param array<mixed>         $slots
     */
    private static function oldValue(mixed $kind, array $map, array $template, array $fields, array $slots): mixed
    {
        $target = (string) ($template['shopware_target'] ?? '');
        $custom = self::map($fields['customFields'] ?? null);

        return match ($kind) {
            'native' => $fields[$map['field'] ?? $target] ?? null,
            'customfield' => $custom[$map['text'] ?? $target] ?? null,
            'customfield_faq' => array_map(
                static fn (mixed $item): array => self::pair($custom[self::map($item)['frage'] ?? ''] ?? null, $custom[self::map($item)['antwort'] ?? ''] ?? null),
                array_values(self::map($map['items'] ?? null)),
            ),
            'editor_slot' => $slots[$map['slot_id'] ?? (str_starts_with($target, 'cms_slot:') ? substr($target, 9) : $target)] ?? null,
            default => null,
        };
    }

    /**
     * @param array<string, mixed>      $template
     * @param array<string, mixed>|null $draft
     */
    private static function newValue(array $template, ?array $draft): mixed
    {
        if (null === $draft) {
            return null;
        }

        return match ($template['store_as']) {
            'extra', 'defined_terms_json' => self::map($draft['extra'])[$template['field_key']] ?? null,
            'keywords' => $draft['target_keywords'],
            default => $draft[$template['store_as']] ?? null,
        };
    }

    /**
     * @return string|list<string>|null
     */
    private static function display(mixed $value): string|array|null
    {
        if (null === $value || '' === $value || [] === $value) {
            return null;
        }
        if (\is_scalar($value)) {
            return (string) $value;
        }
        if (\is_array($value) && array_is_list($value)) {
            return array_map(static function (mixed $item): string {
                $pair = self::map($item);
                if (\array_key_exists('frage', $pair) && \array_key_exists('antwort', $pair)) {
                    return \sprintf('%s → %s', self::text($pair['frage']), self::text($pair['antwort']));
                }

                return self::text($item);
            }, $value);
        }

        return self::text($value);
    }

    private static function text(mixed $value): string
    {
        if (null === $value) {
            return '—';
        }

        return \is_scalar($value) ? (string) $value : json_encode($value, \JSON_THROW_ON_ERROR | \JSON_UNESCAPED_UNICODE | \JSON_UNESCAPED_SLASHES);
    }

    /**
     * @return array{frage: mixed, antwort: mixed}
     */
    private static function pair(mixed $question, mixed $answer): array
    {
        return ['frage' => $question, 'antwort' => $answer];
    }

    /**
     * @param non-empty-string $separator
     *
     * @return list<string>
     */
    private static function split(string $value, string $separator): array
    {
        return array_values(array_filter(array_map(trim(...), explode($separator, $value)), static fn (string $part): bool => '' !== $part));
    }

    /**
     * @return array<mixed>
     */
    private static function map(mixed $value): array
    {
        return \is_array($value) ? $value : [];
    }
}
