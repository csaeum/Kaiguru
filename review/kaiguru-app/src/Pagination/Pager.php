<?php

declare(strict_types=1);

namespace App\Pagination;

/**
 * Seitenberechnung für Listen. Eine zu große Seitenzahl landet auf der letzten Seite.
 */
final readonly class Pager
{
    public int $pages;
    public int $page;
    public int $offset;

    public function __construct(public int $total, public int $pageSize, int $requested)
    {
        $this->pages = max(1, (int) ceil($total / $pageSize));
        $this->page = min(max(1, $requested), $this->pages);
        $this->offset = ($this->page - 1) * $pageSize;
    }

    /**
     * Seitenzahlen für die Navigation, null steht für eine Lücke.
     *
     * @return list<int|null>
     */
    public function window(): array
    {
        $shown = array_unique([1, $this->pages, ...range(max(1, $this->page - 2), min($this->pages, $this->page + 2))]);
        sort($shown);

        $window = [];
        $previous = 0;
        foreach ($shown as $number) {
            if ($number - $previous > 1) {
                $window[] = null;
            }
            $window[] = $number;
            $previous = $number;
        }

        return $window;
    }
}
