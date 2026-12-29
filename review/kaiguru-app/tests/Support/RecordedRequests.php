<?php

declare(strict_types=1);

namespace App\Tests\Support;

use Symfony\Component\HttpClient\Response\MockResponse;
use Symfony\Contracts\HttpClient\ResponseInterface;

/**
 * Antwortet im Test statt echter HTTP-Server und merkt sich die Anfragen.
 */
final class RecordedRequests
{
    /** @var list<array{method: string, url: string, options: array<string, mixed>}> */
    public array $requests = [];

    public int $status = 200;

    public string $body = 'kaputt';

    /** @var array<string, array{0: int, 1: string}> Antworten je URL-Teilstring, haben Vorrang vor status/body */
    public array $routes = [];

    /**
     * @param array<string, mixed> $options
     */
    public function __invoke(string $method, string $url, array $options = []): ResponseInterface
    {
        $this->requests[] = ['method' => $method, 'url' => $url, 'options' => $options];

        foreach ($this->routes as $part => [$status, $body]) {
            if (str_contains($url, $part)) {
                return new MockResponse($body, ['http_code' => $status]);
            }
        }

        return new MockResponse($this->body, ['http_code' => $this->status]);
    }
}
