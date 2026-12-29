<?php

declare(strict_types=1);

namespace App\Tests\Task;

use App\Task\TaskStatus;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * Die Übergangstabelle muss genau das erlauben, was die Knöpfe der Oberfläche anbieten.
 */
final class TaskStatusTransitionTest extends TestCase
{
    /**
     * @return iterable<string, array{string, string, bool, bool}>
     */
    public static function cases(): iterable
    {
        yield 'weiter' => ['open', 'briefing', false, true];
        yield 'zurück' => ['researching', 'briefing', false, true];
        yield 'erneut starten' => ['creating', 'creating', false, true];
        yield 'QA zu Review' => ['qa', 'review', false, true];
        yield 'Neustart freigegeben' => ['approved', 'approved', false, true];
        yield 'Zurück aus freigegeben' => ['approved', 'review', false, true];
        yield 'Wiederholung nach QA-Fehler' => ['qa_failed', 'qa', false, true];
        yield 'Wiederholung nach Veröffentlichungsfehler' => ['publish_failed', 'approved', false, true];
        yield 'Review nur über den Entwurf' => ['review', 'approved', false, false];
        yield 'Review über den Entwurf' => ['review', 'approved', true, true];
        yield 'Ablehnung über den Entwurf' => ['review', 'creating', true, true];
        yield 'nie veröffentlicht per Knopf' => ['approved', 'published', false, false];
        yield 'nie veröffentlicht per Entwurf' => ['review', 'published', true, false];
        yield 'überspringen' => ['open', 'creating', false, false];
        yield 'unbekannt' => ['open', 'unsinn', false, false];
        yield 'offen kein Neustart' => ['open', 'open', false, false];
    }

    #[DataProvider('cases')]
    public function testTransition(string $from, string $to, bool $viaDraftReview, bool $allowed): void
    {
        self::assertSame($allowed, TaskStatus::isTransitionAllowed($from, $to, $viaDraftReview));
    }

    public function testEveryButtonOfTheUiIsAllowed(): void
    {
        foreach (TaskStatus::ORDER as $from) {
            foreach ([true, false] as $withWorldSwitch) {
                foreach ([TaskStatus::next($from, $withWorldSwitch), TaskStatus::previous($from, $withWorldSwitch)] as $to) {
                    if (null === $to || 'published' === $to) {
                        continue;
                    }
                    self::assertTrue(TaskStatus::isTransitionAllowed($from, $to), "$from → $to");
                }
            }
        }
    }
}
