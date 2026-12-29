<?php

declare(strict_types=1);

namespace App\Tests\Status;

use App\Status\CronSchedule;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class CronScheduleTest extends TestCase
{
    /**
     * @return iterable<string, array{string, string, ?string}>
     */
    public static function cases(): iterable
    {
        yield 'daily, later today' => ['0 30 6 * * *', '2026-11-21 05:00:00', '2026-11-21 06:30:00'];
        yield 'daily, already past' => ['0 30 6 * * *', '2026-11-21 06:30:00', '2026-11-22 06:30:00'];
        yield 'weekly sunday' => ['0 20 6 * * 0', '2026-11-21 12:00:00', '2026-11-22 06:20:00'];
        yield 'weekly monday' => ['0 0 3 * * 1', '2026-11-21 12:00:00', '2026-11-23 03:00:00'];
        yield 'first of month' => ['0 0 5 1 * *', '2026-11-21 12:00:00', '2026-12-01 05:00:00'];
        yield 'year change' => ['0 0 5 1 * *', '2026-12-15 00:00:00', '2027-01-01 05:00:00'];
        yield 'sunday as 7' => ['0 0 4 * * 7', '2026-11-21 12:00:00', '2026-11-22 04:00:00'];
        yield 'day and weekday are alternatives' => ['0 0 5 1 * 1', '2026-11-21 12:00:00', '2026-11-23 05:00:00'];
        yield 'list of hours' => ['0 0 6,18 * * *', '2026-11-21 07:00:00', '2026-11-21 18:00:00'];
        yield 'unsupported step' => ['0 */5 * * * *', '2026-11-21 07:00:00', null];
        yield 'wrong field count' => ['0 0 5 * *', '2026-11-21 07:00:00', null];
        yield 'out of range' => ['0 61 5 * * *', '2026-11-21 07:00:00', null];
    }

    #[DataProvider('cases')]
    public function testNextRun(string $schedule, string $from, ?string $expected): void
    {
        $next = CronSchedule::next($schedule, new \DateTimeImmutable($from, new \DateTimeZone('UTC')));

        self::assertSame($expected, $next?->format('Y-m-d H:i:s'));
    }
}
