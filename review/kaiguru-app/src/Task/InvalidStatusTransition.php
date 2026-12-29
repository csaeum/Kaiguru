<?php

declare(strict_types=1);

namespace App\Task;

/**
 * Der gewünschte Statuswechsel ist vom aktuellen Status aus nicht vorgesehen.
 */
final class InvalidStatusTransition extends \DomainException
{
    public function __construct(public readonly string $from, public readonly string $to)
    {
        parent::__construct(\sprintf('Der Wechsel von „%s“ nach „%s“ ist nicht vorgesehen.', TaskStatus::LABELS[$from] ?? $from, TaskStatus::LABELS[$to] ?? $to));
    }
}
