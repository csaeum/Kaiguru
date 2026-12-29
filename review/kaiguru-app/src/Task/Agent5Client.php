<?php

declare(strict_types=1);

namespace App\Task;

use Psr\Log\LoggerInterface;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Contracts\HttpClient\Exception\ExceptionInterface;
use Symfony\Contracts\HttpClient\HttpClientInterface;

/**
 * Direkte Aufrufe an Agent 5. Ohne AGENT5_URL ist alles abgeschaltet, damit lokal nichts einen Shop erreicht.
 */
final readonly class Agent5Client
{
    public function __construct(
        private HttpClientInterface $httpClient,
        private LoggerInterface $logger,
        #[Autowire('%env(AGENT5_URL)%')]
        private string $url,
        #[Autowire('%env(INTERNAL_AGENT_TOKEN)%')]
        private string $token,
    ) {
    }

    public function isConfigured(): bool
    {
        return '' !== $this->url;
    }

    /**
     * Fehler werden nur protokolliert, die Aufgabenseite soll deswegen nicht ausfallen.
     *
     * @return list<array{id: string, name: string}>
     */
    public function erlebniswelten(string $tenant): array
    {
        if (!$this->isConfigured()) {
            return [];
        }

        try {
            $response = $this->httpClient->request('GET', $this->endpoint('/erlebniswelten'), [
                'query' => ['tenant' => $tenant],
                'headers' => ['X-Internal-Token' => $this->token],
                'timeout' => 15,
            ]);
            $options = [];
            foreach ($response->toArray() as $option) {
                if (\is_array($option) && isset($option['id'], $option['name']) && \is_string($option['id']) && \is_string($option['name'])) {
                    $options[] = ['id' => $option['id'], 'name' => $option['name']];
                }
            }

            return $options;
        } catch (ExceptionInterface $error) {
            $this->logger->warning('Agent 5 did not return the Erlebniswelten: {error}', ['error' => $error->getMessage()]);

            return [];
        }
    }

    /**
     * @return array<mixed>
     *
     * @throws Agent5Failure
     */
    public function discover(string $tenant, int $taskId): array
    {
        return $this->post('/discover', ['task_id' => $taskId, 'tenant' => $tenant], 60);
    }

    /**
     * Agent 5 nimmt den Auftrag nur an und schreibt danach im Hintergrund.
     *
     * @throws Agent5Failure
     */
    public function restore(string $tenant, int $backupId): void
    {
        $this->post(\sprintf('/restore/%d', $backupId), ['tenant' => $tenant], 30);
    }

    /**
     * Holt die Shopware-Sprach-UUIDs in die Marktzuordnung des Mandanten.
     *
     * @return array<mixed>
     *
     * @throws Agent5Failure
     */
    public function syncLanguages(string $tenant): array
    {
        return $this->post('/languages/sync', ['tenant' => $tenant], 60);
    }

    /**
     * @param array<string, mixed> $payload
     *
     * @return array<mixed>
     *
     * @throws Agent5Failure
     */
    private function post(string $path, array $payload, int $timeout): array
    {
        if (!$this->isConfigured()) {
            throw new Agent5Failure('Agent 5 ist hier nicht eingerichtet.');
        }

        try {
            $response = $this->httpClient->request('POST', $this->endpoint($path), [
                'json' => $payload,
                'headers' => ['X-Internal-Token' => $this->token],
                'timeout' => $timeout,
            ]);
            if (200 !== $response->getStatusCode()) {
                throw new Agent5Failure(\sprintf('Agent 5 antwortet mit HTTP %d: %s', $response->getStatusCode(), mb_substr($response->getContent(false), 0, 200)));
            }

            return $response->toArray();
        } catch (ExceptionInterface $error) {
            throw new Agent5Failure(mb_substr($error->getMessage(), 0, 200), 0, $error);
        }
    }

    private function endpoint(string $path): string
    {
        return rtrim($this->url, '/').$path;
    }
}
