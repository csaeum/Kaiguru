<?php

declare(strict_types=1);

namespace App\Settings;

/**
 * Die Prompt-Dateien der Agenten als Referenz für „Von Datei zurücksetzen“. Das Verzeichnis
 * `agents/agent3/prompts` ist schreibgeschützt in den Container gemountet. Ein neuer Prompt-Schlüssel
 * braucht hier einen Eintrag, sonst gibt es für ihn keinen Zurücksetzen-Knopf.
 */
final class PromptReferenceFiles
{
    public const FILES = [
        'house_style' => 'house_style.txt',
        'product_page_task' => 'product_page.task.txt',
        'product_page_user' => 'product_page.user.txt',
        'category_task' => 'category.task.txt',
        'category_user' => 'category.user.txt',
        'glossary_task' => 'glossary.task.txt',
        'blog_task' => 'blog.task.txt',
        'blog_user' => 'blog.user.txt',
        'sulu_blog_task' => 'sulu_blog.task.txt',
        'sulu_page_task' => 'sulu_page.task.txt',
        'market_derive_system' => 'market_derive.system.txt',
        'market_derive_user' => 'market_derive.user.txt',
        'social_facebook_system' => 'social_facebook.system.txt',
        'social_instagram_system' => 'social_instagram.system.txt',
        'social_linkedin_system' => 'social_linkedin.system.txt',
        'social_newsletter_system' => 'social_newsletter.system.txt',
        'social_pinterest_system' => 'social_pinterest.system.txt',
        'social_user' => 'social.user.txt',
    ];

    public function __construct(private readonly string $directory)
    {
    }

    public function hasFile(string $key): bool
    {
        return isset(self::FILES[$key]);
    }

    /**
     * @return string|null der Dateiinhalt, null ohne Zuordnung oder wenn die Datei fehlt
     */
    public function read(string $key): ?string
    {
        if (!$this->hasFile($key)) {
            return null;
        }
        $path = rtrim($this->directory, '/').'/'.self::FILES[$key];
        $content = is_file($path) ? file_get_contents($path) : false;

        return false === $content ? null : $content;
    }
}
