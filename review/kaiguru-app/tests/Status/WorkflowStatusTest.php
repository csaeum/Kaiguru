<?php

declare(strict_types=1);

namespace App\Tests\Status;

use App\Status\WorkflowStatus;
use PHPUnit\Framework\TestCase;
use Psr\Log\NullLogger;
use Symfony\Component\HttpClient\MockHttpClient;
use Symfony\Component\HttpClient\Response\MockResponse;

final class WorkflowStatusTest extends TestCase
{
    private function client(MockResponse|\Closure $response, string $key = 'k'): WorkflowStatus
    {
        return new WorkflowStatus(new MockHttpClient($response), new NullLogger(), 'http://n8n/api/v1', $key, 'http://dify/v1', $key);
    }

    public function testUnconfiguredReturnsNull(): void
    {
        $status = $this->client(new MockResponse('{}'), '');

        self::assertNull($status->n8n());
        self::assertNull($status->dify());
    }

    public function testUnreachableReturnsNullInsteadOfThrowing(): void
    {
        $status = $this->client(new MockResponse('', ['http_code' => 500]));

        self::assertNull($status->n8n());
        self::assertNull($status->dify());
    }

    public function testReadsN8nExecutionsWithDuration(): void
    {
        $body = json_encode(['data' => [['status' => 'success', 'mode' => 'webhook', 'startedAt' => '2026-11-21T10:00:00.000Z', 'stoppedAt' => '2026-11-21T10:00:12.000Z']]], JSON_THROW_ON_ERROR);
        $runs = $this->client(new MockResponse($body))->n8n();

        self::assertNotNull($runs);
        self::assertSame('success', $runs[0]['status']);
        self::assertSame(12.0, $runs[0]['duration']);
    }

    public function testReadsDifyRunsAndKeepsTheError(): void
    {
        $body = json_encode(['data' => [['workflow_run' => ['status' => 'failed', 'created_at' => 1795000000, 'finished_at' => 1795000009, 'elapsed_time' => 9.5, 'total_tokens' => 120, 'error' => 'boom']]]], JSON_THROW_ON_ERROR);
        $runs = $this->client(new MockResponse($body))->dify();

        self::assertNotNull($runs);
        self::assertSame('failed', $runs[0]['status']);
        self::assertSame('boom', $runs[0]['error']);
        self::assertSame(120, $runs[0]['tokens']);
        self::assertSame(1795000000, $runs[0]['started']?->getTimestamp());
    }

    public function testEmptyListIsNotTheSameAsUnavailable(): void
    {
        self::assertSame([], $this->client(new MockResponse('{"data": []}'))->n8n());
    }
}
