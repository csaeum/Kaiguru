<?php

declare(strict_types=1);

namespace App\Chart;

/**
 * Schreibt die Downloads des Crawl-Exports als CSV für das deutsche Excel: UTF-8 mit BOM, Semikolon als Trenner.
 *
 * Titel, Überschriften und URLs stammen aus Fremdseiten. Beginnt eine Zelle mit =, +, - oder @ (oder mit Tabulator
 * oder Zeilenumbruch), führt Excel sie als Formel aus. Solche Zellen bekommen deshalb ein führendes Hochkomma.
 */
final class CrawlExportCsv
{
    private const BOM = "\xEF\xBB\xBF";

    /** Nach so vielen Zeilen wird der Puffer an den Client geschickt, damit große Dateien nicht im Speicher landen. */
    private const FLUSH_EVERY = 2000;

    /**
     * @param resource                              $out
     * @param list<string>                          $header
     * @param iterable<list<string|int|float|null>> $rows
     */
    public static function write($out, array $header, iterable $rows): void
    {
        fwrite($out, self::BOM);
        self::line($out, $header);

        $count = 0;
        foreach ($rows as $row) {
            self::line($out, $row);
            if (0 === ++$count % self::FLUSH_EVERY && 'cli' !== \PHP_SAPI) {
                flush();
            }
        }
        fclose($out);
    }

    /**
     * Zelle ohne Formelwirkung: ein führendes Hochkomma macht sie in Excel zu Text.
     */
    public static function cell(string|int|float|null $value): string
    {
        $text = null === $value ? '' : (string) $value;
        if ('' !== $text && 1 === preg_match('/^[=+\-@\t\r]/', $text)) {
            return "'".$text;
        }

        return $text;
    }

    /**
     * @param resource                      $out
     * @param list<string|int|float|null> $cells
     */
    private static function line($out, array $cells): void
    {
        // The escape character is switched off (PHP 8.4 deprecates the default), quotes are doubled as usual.
        fputcsv($out, array_map(self::cell(...), $cells), ';', '"', '', "\r\n");
    }
}
