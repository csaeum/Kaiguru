<?php

declare(strict_types=1);

namespace App\Tests\Controller;

use PHPUnit\Framework\Attributes\DataProvider;
use Symfony\Bundle\FrameworkBundle\Test\KernelTestCase;
use Twig\Environment;

/**
 * Die Fehlerseiten werden direkt gerendert: im Testmodus zeigt Symfony sonst die Debug-Ansicht
 * statt der eigenen Templates.
 */
final class ErrorPagesTest extends KernelTestCase
{
    /**
     * @return iterable<string, array{string, int, string}>
     */
    public static function pages(): iterable
    {
        yield '404' => ['error404', 404, 'Seite nicht gefunden'];
        yield '403' => ['error403', 403, 'Kein Zugriff'];
        yield 'andere Fehler' => ['error', 500, 'Es ist ein Fehler aufgetreten'];
    }

    #[DataProvider('pages')]
    public function testErrorPageIsGermanAndHidesDetails(string $template, int $status, string $title): void
    {
        self::bootKernel();
        /** @var Environment $twig */
        $twig = self::getContainer()->get('twig');

        $html = $twig->render(\sprintf('bundles/TwigBundle/Exception/%s.html.twig', $template), [
            'status_code' => $status,
            'status_text' => 'Internal',
            'exception' => new \RuntimeException('geheime-interne-Meldung'),
        ]);

        self::assertStringContainsString($title, $html);
        self::assertStringContainsString(\sprintf('Fehler %d', $status), $html);
        self::assertStringNotContainsString('Oops', $html);
        self::assertStringNotContainsString('geheime-interne-Meldung', $html);
    }
}
