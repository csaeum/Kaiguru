<?php

declare(strict_types=1);

namespace App\Task;

use App\Tenant\Market;
use App\Url\HttpUrl;
use Symfony\Component\HttpFoundation\InputBag;

/**
 * Eingaben für eine neue Aufgabe. Vor fromForm() muss formError() null geliefert haben.
 */
final readonly class NewTask
{
    public const TASK_TYPES = [
        'seo_opportunity' => 'SEO-Opportunity',
        'product' => 'Produkt',
        'category' => 'Kategorie',
        'blog' => 'Blog',
    ];

    public function __construct(
        public string $title,
        public string $cmsType,
        public string $locale,
        public ?string $url,
        public string $priority,
        public bool $createSocialPosts,
        public bool $analyzeCompetitors,
        public string $createdBy,
        public string $taskType = 'seo_opportunity',
        public bool $autoAdvance = true,
        public ?string $notes = null,
        public ?string $customPrompt = null,
    ) {
    }

    /**
     * @param InputBag<string> $input
     * @param list<string>|null $locales erlaubte Märkte des Mandanten, ohne Angabe alle bekannten
     */
    public static function formError(InputBag $input, ?array $locales = null): ?string
    {
        $url = trim($input->getString('url'));

        return match (true) {
            '' === trim($input->getString('title')) => 'Bitte einen Namen angeben.',
            !isset(CmsType::LABELS[$input->getString('cms_type')]) => 'Unbekannter CMS-Typ.',
            !\in_array($input->getString('locale'), $locales ?? array_keys(Market::CHANNELS), true) => 'Unbekannte Locale.',
            !\in_array($input->getString('priority'), ['high', 'medium', 'low'], true) => 'Unbekannte Priorität.',
            !isset(self::TASK_TYPES[$input->getString('task_type', 'seo_opportunity')]) => 'Unbekannter Aufgaben-Typ.',
            '' !== $url && !HttpUrl::isValid($url) => 'Die URL muss mit http:// oder https:// beginnen.',
            default => null,
        };
    }

    /**
     * @param InputBag<string> $input
     */
    public static function fromForm(InputBag $input, string $createdBy, bool $autoAdvance): self
    {
        $optional = static function (string $name) use ($input): ?string {
            $value = trim($input->getString($name));

            return '' === $value ? null : $value;
        };

        return new self(
            trim($input->getString('title')),
            $input->getString('cms_type'),
            $input->getString('locale'),
            $optional('url'),
            $input->getString('priority'),
            $input->getBoolean('create_social_posts'),
            $input->getBoolean('analyze_competitors'),
            $createdBy,
            $input->getString('task_type', 'seo_opportunity'),
            $autoAdvance,
            $optional('notes'),
            $optional('custom_prompt'),
        );
    }
}
