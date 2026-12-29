<?php

declare(strict_types=1);

namespace App\Status;

/**
 * Nächster Lauf eines Ofelia-Zeitplans (sechs Felder: Sekunde Minute Stunde Tag Monat Wochentag, UTC).
 *
 * Unterstützt `*`, Einzelwerte und Listen mit Komma, mehr nutzen die Jobs nicht. Alles andere
 * (Bereiche, Schritte, `@daily`) ergibt null, damit die Seite „unbekannt“ zeigt statt eines falschen Wertes.
 * Wie bei Cron gilt: Sind Tag und Wochentag beide eingeschränkt, genügt einer von beiden.
 */
final class CronSchedule
{
    /** Wie weit in die Zukunft gesucht wird (Tage). Reicht für „jeden 1. des Monats“ mit Reserve. */
    private const HORIZON_DAYS = 400;

    public static function next(string $schedule, \DateTimeImmutable $from): ?\DateTimeImmutable
    {
        $fields = preg_split('/\s+/', trim($schedule));
        if (false === $fields || 6 !== \count($fields)) {
            return null;
        }
        $parsed = [];
        foreach ($fields as $i => $field) {
            $max = [59, 59, 23, 31, 12, 7][$i];
            $min = [0, 0, 0, 1, 1, 0][$i];
            $parsed[$i] = self::parse($field, $min, $max);
            if (false === $parsed[$i]) {
                return null;
            }
        }
        [$seconds, $minutes, $hours, $days, $months, $weekdays] = $parsed;
        if (null !== $weekdays) {
            $weekdays = array_values(array_unique(array_map(static fn (int $d): int => $d % 7, $weekdays)));
        }

        $from = $from->setTimezone(new \DateTimeZone('UTC'));
        for ($offset = 0; $offset <= self::HORIZON_DAYS; ++$offset) {
            $day = $from->setTime(0, 0)->modify('+'.$offset.' days');
            if (null !== $months && !\in_array((int) $day->format('n'), $months, true)) {
                continue;
            }
            $dayOk = null === $days || \in_array((int) $day->format('j'), $days, true);
            $weekdayOk = null === $weekdays || \in_array((int) $day->format('w'), $weekdays, true);
            $matches = (null !== $days && null !== $weekdays) ? ($dayOk || $weekdayOk) : ($dayOk && $weekdayOk);
            if (!$matches) {
                continue;
            }
            foreach ($hours ?? range(0, 23) as $h) {
                foreach ($minutes ?? range(0, 59) as $m) {
                    foreach ($seconds ?? range(0, 59) as $s) {
                        $candidate = $day->setTime($h, $m, $s);
                        if ($candidate > $from) {
                            return $candidate;
                        }
                    }
                }
            }
        }

        return null;
    }

    /**
     * @return list<int>|null|false null = jeder Wert, false = nicht unterstützt
     */
    private static function parse(string $field, int $min, int $max): array|null|false
    {
        if ('*' === $field) {
            return null;
        }
        $values = [];
        foreach (explode(',', $field) as $part) {
            if (1 !== preg_match('/^\d+$/', $part) || (int) $part < $min || (int) $part > $max) {
                return false;
            }
            $values[] = (int) $part;
        }

        return $values;
    }
}
