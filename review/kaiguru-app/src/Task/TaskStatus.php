<?php

declare(strict_types=1);

namespace App\Task;

/**
 * Status einer Aufgabe und ihre Spalten auf dem Board.
 * QA dauert nur Sekunden und läuft deshalb in der Review-Spalte mit, Veröffentlichtes hat eine eigene Seite.
 */
final class TaskStatus
{
    public const LABELS = [
        'open' => 'Offen',
        'briefing' => 'Briefing',
        'researching' => 'Recherche',
        'switching_erlebniswelt' => 'Erlebniswelt-Wechsel',
        'creating' => 'Erstellen',
        'qa' => 'QA',
        'qa_failed' => 'QA fehlgeschlagen',
        'review' => 'Review',
        'approved' => 'Freigegeben',
        'published' => 'Veröffentlicht',
        'publish_failed' => 'Veröffentlichung fehlgeschlagen',
    ];

    public const ORDER = ['open', 'briefing', 'researching', 'switching_erlebniswelt', 'creating', 'qa', 'review', 'approved', 'published'];

    /** Diese Status starten über n8n einen Agenten. */
    public const TRIGGERS = ['briefing', 'researching', 'switching_erlebniswelt', 'creating', 'qa', 'approved'];

    public const BOARD_COLUMNS = ['open', 'briefing', 'researching', 'switching_erlebniswelt', 'creating', 'review', 'approved'];

    private const COLUMN_ALIASES = ['qa' => 'review', 'qa_failed' => 'review', 'publish_failed' => 'approved'];

    /** Agent je Status. Ohne erfolgreichen Lauf überspringt „weiter“ diesen Schritt. */
    public const STEP_AGENTS = ['briefing' => 'agent1', 'researching' => 'agent2', 'creating' => 'agent3', 'qa' => 'agent4', 'approved' => 'agent5'];

    public const AGENT_LABELS = ['agent1' => 'Briefing', 'agent2' => 'Recherche', 'agent3' => 'Erstellen', 'agent4' => 'QA', 'agent5' => 'Veröffentlichen'];

    /**
     * Nächster Status. Aus Review führt nur die Freigabe des Entwurfs weiter. Ohne vorgemerkte Erlebniswelt
     * entfällt der Erlebniswelt-Wechsel: Agent 2 überspringt ihn ebenfalls.
     */
    public static function next(string $status, bool $withWorldSwitch = true): ?string
    {
        $index = array_search($status, self::ORDER, true);
        if (false === $index || 'review' === $status) {
            return null;
        }

        return self::neighbour($index + 1, 1, $withWorldSwitch);
    }

    public static function previous(string $status, bool $withWorldSwitch = true): ?string
    {
        $index = array_search($status, self::ORDER, true);
        // Aus „Veröffentlicht“ führt kein Knopf zurück: ein Klick würde Agent 5 die Seite erneut schreiben lassen.
        if (false === $index || 'published' === $status) {
            return null;
        }

        return self::neighbour($index - 1, -1, $withWorldSwitch);
    }

    /**
     * Erlaubte Wechsel über die Oberfläche: zurück, weiter und erneut starten, genau wie die Knöpfe sie anbieten.
     * „Veröffentlicht“ setzt nur Agent 5. „Freigegeben“ erreicht man aus Review nur über die Freigabe des Entwurfs
     * (`$viaDraftReview`), über den Statusknopf nur als Neustart oder aus „Veröffentlichung fehlgeschlagen“.
     */
    public static function isTransitionAllowed(string $from, string $to, bool $viaDraftReview = false): bool
    {
        if (!isset(self::LABELS[$from], self::LABELS[$to]) || 'published' === $to) {
            return false;
        }
        if ($viaDraftReview) {
            // Freigabe und Ablehnung eines Entwurfs, die Aufgabe zieht mit.
            return \in_array($to, ['approved', 'creating'], true) && !\in_array($from, ['open', 'published'], true);
        }
        if ('approved' === $to) {
            return \in_array($from, ['approved', 'publish_failed'], true);
        }
        if ($from === $to) {
            return \in_array($to, self::TRIGGERS, true);
        }
        $retries = ['qa_failed' => ['qa', 'creating'], 'publish_failed' => ['review']];
        if (isset($retries[$from])) {
            return \in_array($to, $retries[$from], true);
        }
        foreach ([true, false] as $withWorldSwitch) {
            if ($to === self::next($from, $withWorldSwitch) || $to === self::previous($from, $withWorldSwitch)) {
                return true;
            }
        }

        return false;
    }

    private static function neighbour(int $index, int $step, bool $withWorldSwitch): ?string
    {
        if (!$withWorldSwitch && 'switching_erlebniswelt' === (self::ORDER[$index] ?? null)) {
            $index += $step;
        }

        return self::ORDER[$index] ?? null;
    }

    /**
     * Schritte für die Fortschrittsleiste. Fehlgeschlagene Stufen zählen als Schritt „QA“ bzw. „Freigegeben“
     * mit Zustand `failed`. Der Erlebniswelt-Wechsel erscheint nur, wenn er vorgemerkt ist oder gerade läuft.
     *
     * @return list<array{key: string, label: string, state: string}>
     */
    public static function steps(string $status, bool $withWorldSwitch): array
    {
        $failed = ['qa_failed' => 'qa', 'publish_failed' => 'approved'];
        $key = $failed[$status] ?? $status;
        $order = array_values(array_filter(
            self::ORDER,
            static fn (string $step): bool => $withWorldSwitch || 'switching_erlebniswelt' !== $step || 'switching_erlebniswelt' === $status,
        ));
        $current = array_search($key, $order, true);

        $steps = [];
        foreach ($order as $index => $step) {
            $state = 'todo';
            if (false !== $current) {
                if ('published' === $key || $index < $current) {
                    $state = 'done';
                } elseif ($index === $current) {
                    $state = isset($failed[$status]) ? 'failed' : 'current';
                }
            }
            $steps[] = ['key' => $step, 'label' => self::LABELS[$step], 'state' => $state];
        }

        return $steps;
    }

    /**
     * Verteilt Aufgaben auf die Spalten und ergänzt je Aufgabe die anderen Märkte derselben URL.
     *
     * @param list<array<string, mixed>> $tasks
     *
     * @return array<string, list<array<string, mixed>>>
     */
    public static function board(array $tasks): array
    {
        $byUrl = [];
        foreach ($tasks as $task) {
            if (null !== $task['url']) {
                $byUrl[(string) $task['url']][] = ['id' => $task['id'], 'locale' => $task['locale']];
            }
        }

        $columns = array_fill_keys(self::BOARD_COLUMNS, []);
        foreach ($tasks as $task) {
            $status = (string) $task['status'];
            $column = self::COLUMN_ALIASES[$status] ?? $status;
            $task['siblings'] = array_values(array_filter(
                null === $task['url'] ? [] : $byUrl[(string) $task['url']],
                static fn (array $sibling): bool => $sibling['id'] !== $task['id'],
            ));
            $columns[isset($columns[$column]) ? $column : 'open'][] = $task;
        }

        return $columns;
    }
}
