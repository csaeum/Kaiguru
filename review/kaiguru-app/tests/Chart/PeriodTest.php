<?php

declare(strict_types=1);

namespace App\Tests\Chart;

use App\Chart\Period;
use PHPUnit\Framework\TestCase;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;

final class PeriodTest extends TestCase
{
    public function testDefaultAndPreset(): void
    {
        self::assertSame(90, Period::fromRequest(new Request(), 90)->preset);
        $period = Period::fromRequest(new Request(['range' => '30']), 90);
        self::assertSame(30, $period->preset);
        self::assertSame('letzte 30 Tage', $period->label());
        self::assertSame(['range' => 30], $period->query());
    }

    public function testCustomRangeIsKeptAndSwappedWhenReversed(): void
    {
        $period = Period::fromRequest(new Request(['from' => '2026-03-10', 'to' => '2026-01-05']), 90);

        self::assertNull($period->preset);
        self::assertSame(['2026-01-05', '2026-03-10'], $period->bounds());
        self::assertSame('05.01.2026 bis 10.03.2026', $period->label());
        self::assertSame(['from' => '2026-01-05', 'to' => '2026-03-10'], $period->query());
    }

    /**
     * @param array<string, string> $query
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('badInput')]
    public function testMalformedInputIsRejected(array $query): void
    {
        $this->expectException(BadRequestHttpException::class);
        Period::fromRequest(new Request($query), 90);
    }

    /**
     * @return iterable<string, array{0: array<string, string>}>
     */
    public static function badInput(): iterable
    {
        yield 'unknown preset' => [['range' => '45']];
        yield 'not a number' => [['range' => 'abc']];
        yield 'only from' => [['from' => '2026-01-01']];
        yield 'invalid date' => [['from' => '2026-02-30', 'to' => '2026-03-01']];
        yield 'wrong format' => [['from' => '01.01.2026', 'to' => '02.01.2026']];
        yield 'more than ten years' => [['from' => '2010-01-01', 'to' => '2026-01-01']];
    }
}
