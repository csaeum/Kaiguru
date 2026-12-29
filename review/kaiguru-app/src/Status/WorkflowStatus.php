<?php

declare(strict_types=1);

namespace App\Status;

use Psr\Log\LoggerInterface;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Contracts\HttpClient\Exception\ExceptionInterface;
use Symfony\Contracts\HttpClient\HttpClientInterface;

/**
 * Letzte Läufe von n8n und Dify, live aus deren Schnittstellen gelesen (keine eigene Tabelle).
 * Rückgabe null heißt „nicht eingerichtet oder nicht erreichbar“, eine leere Liste heißt „keine Läufe“.
 */
final readonly class WorkflowStatus
{
    private const TIMEOUT = 10;

    public function __construct(
        private HttpClientInterface $httpClient,
        private LoggerInterface $logger,
        #[Autowire('%env(N8N_API_URL)%')]
        private string $n8nUrl,
        #[Autowire('%env(N8N_API_KEY)%')]
        private string $n8nKey,
        #[Autowire('%env(DIFY_API_BASE)%')]
        private string $difyUrl,
        #[Autowire('%env(DIFY_API_KEY)%')]
        private string $difyKey,
    ) {
    }

    /**
     * @return list<array{status: string, mode: ?string, started: ?\DateTimeImmutable, finished: ?\DateTimeImmutable, duration: ?float}>|null
     */
    public function n8n(int $limit = 10): ?array
    {
        if ('' === $this->n8nUrl || '' === $this->n8nKey) {
            return null;
        }
        try {
            $data = $this->httpClient->request('GET', rtrim($this->n8nUrl, '/').'/executions', [
                'query' => ['limit' => $limit],
                'headers' => ['X-N8N-API-KEY' => $this->n8nKey],
                'timeout' => self::TIMEOUT,
            ])->toArray()['data'] ?? [];
        } catch (ExceptionInterface $e) {
            $this->logger->warning('n8n-Läufe konnten nicht gelesen werden: '.$e->getMessage());

            return null;
        }

        $rows = [];
        foreach (\is_array($data) ? $data : [] as $item) {
            $started = self::iso($item['startedAt'] ?? null);
            $finished = self::iso($item['stoppedAt'] ?? null);
            $rows[] = [
                'status' => (string) ($item['status'] ?? 'unknown'),
                'mode' => isset($item['mode']) ? (string) $item['mode'] : null,
                'started' => $started,
                'finished' => $finished,
                'duration' => null !== $started && null !== $finished ? (float) ($finished->getTimestamp() - $started->getTimestamp()) : null,
            ];
        }

        return $rows;
    }

    /**
     * @return list<array{status: string, started: ?\DateTimeImmutable, finished: ?\DateTimeImmutable, duration: ?float, tokens: ?int, error: ?string}>|null
     */
    public function dify(int $limit = 10): ?array
    {
        if ('' === $this->difyUrl || '' === $this->difyKey) {
            return null;
        }
        try {
            $data = $this->httpClient->request('GET', rtrim($this->difyUrl, '/').'/workflows/logs', [
                'query' => ['limit' => $limit],
                'auth_bearer' => $this->difyKey,
                'timeout' => self::TIMEOUT,
            ])->toArray()['data'] ?? [];
        } catch (ExceptionInterface $e) {
            $this->logger->warning('Dify-Läufe konnten nicht gelesen werden: '.$e->getMessage());

            return null;
        }

        $rows = [];
        foreach (\is_array($data) ? $data : [] as $item) {
            $run = \is_array($item['workflow_run'] ?? null) ? $item['workflow_run'] : [];
            $rows[] = [
                'status' => (string) ($run['status'] ?? 'unknown'),
                // Dify sends Unix timestamps without a zone, read as UTC.
                'started' => isset($run['created_at']) ? (new \DateTimeImmutable('@'.(int) $run['created_at'])) : null,
                'finished' => isset($run['finished_at']) ? (new \DateTimeImmutable('@'.(int) $run['finished_at'])) : null,
                'duration' => isset($run['elapsed_time']) ? (float) $run['elapsed_time'] : null,
                'tokens' => isset($run['total_tokens']) ? (int) $run['total_tokens'] : null,
                'error' => isset($run['error']) && '' !== $run['error'] ? (string) $run['error'] : null,
            ];
        }

        return $rows;
    }

    private static function iso(mixed $value): ?\DateTimeImmutable
    {
        if (!\is_string($value) || '' === $value) {
            return null;
        }
        try {
            return new \DateTimeImmutable($value);
        } catch (\Exception) {
            return null;
        }
    }
}
