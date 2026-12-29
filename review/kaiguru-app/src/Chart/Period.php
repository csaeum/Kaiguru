<?php

declare(strict_types=1);

namespace App\Chart;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;

/**
 * Zeitraum einer Chart-Seite: ein Preset („letzte N Tage“, Parameter `range`) oder ein eigener
 * Zeitraum (`from` und `to`, jeweils Y-m-d). Ohne Angabe gilt der Standard der Seite.
 */
final readonly class Period
{
    /** Wählbare Presets: Schlüssel = Tage. */
    public const PRESETS = [7 => '7 Tage', 14 => '2 Wochen', 30 => '30 Tage', 90 => '3 Monate', 180 => '6 Monate', 365 => '1 Jahr', 730 => '2 Jahre'];

    private const MAX_DAYS = 3660;

    private function __construct(
        public \DateTimeImmutable $from,
        public \DateTimeImmutable $to,
        public ?int $preset,
    ) {
    }

    public static function lastDays(int $days): self
    {
        $today = new \DateTimeImmutable('today');

        return new self($today->modify(\sprintf('-%d days', $days)), $today, $days);
    }

    public static function fromRequest(Request $request, int $defaultDays): self
    {
        $from = $request->query->getString('from');
        $to = $request->query->getString('to');
        if ('' !== $from || '' !== $to) {
            return self::custom($from, $to);
        }

        $range = $request->query->getString('range');
        if ('' === $range) {
            return self::lastDays($defaultDays);
        }
        if (!ctype_digit($range) || !isset(self::PRESETS[(int) $range])) {
            throw new BadRequestHttpException('Unbekannter Zeitraum.');
        }

        return self::lastDays((int) $range);
    }

    /**
     * Grenzen für `date BETWEEN ? AND ?`.
     *
     * @return array{0: string, 1: string}
     */
    public function bounds(): array
    {
        return [$this->from->format('Y-m-d'), $this->to->format('Y-m-d')];
    }

    /**
     * Query-Parameter, die diesen Zeitraum in einer URL festhalten.
     *
     * @return array<string, int|string>
     */
    public function query(): array
    {
        if (null !== $this->preset) {
            return ['range' => $this->preset];
        }

        return ['from' => $this->from->format('Y-m-d'), 'to' => $this->to->format('Y-m-d')];
    }

    public function label(): string
    {
        if (null !== $this->preset) {
            return 'letzte '.self::PRESETS[$this->preset];
        }

        return $this->from->format('d.m.Y').' bis '.$this->to->format('d.m.Y');
    }

    private static function custom(string $from, string $to): self
    {
        $start = \DateTimeImmutable::createFromFormat('!Y-m-d', $from);
        $end = \DateTimeImmutable::createFromFormat('!Y-m-d', $to);
        if (false === $start || false === $end || $start->format('Y-m-d') !== $from || $end->format('Y-m-d') !== $to) {
            throw new BadRequestHttpException('Ungültiger Zeitraum, erwartet wird von und bis als JJJJ-MM-TT.');
        }
        if ($start > $end) {
            [$start, $end] = [$end, $start];
        }
        if ($start->diff($end)->days > self::MAX_DAYS) {
            throw new BadRequestHttpException('Der Zeitraum darf höchstens zehn Jahre umfassen.');
        }

        return new self($start, $end, null);
    }
}
