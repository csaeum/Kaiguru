<?php

declare(strict_types=1);

namespace App\Task;

use App\Tenant\Schema;
use Doctrine\DBAL\Connection;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\EventDispatcher\Attribute\AsEventListener;
use Symfony\Component\HttpKernel\KernelEvents;
use Symfony\Contracts\HttpClient\HttpClientInterface;

/**
 * Meldet Statuswechsel an n8n, das den passenden Agenten startet. Gesendet wird erst, nachdem
 * die Antwort beim Browser ist. Ein Fehler landet bei den Agent-Fehlern der Aufgabe.
 */
final class N8nTrigger
{
    /** @var list<array{tenant: string, task_id: int, status: string, task_type: string}> */
    private array $pending = [];

    public function __construct(
        private readonly HttpClientInterface $httpClient,
        private readonly Connection $connection,
        #[Autowire('%env(N8N_WEBHOOK_URL)%')]
        private readonly string $webhookUrl,
        #[Autowire('%env(INTERNAL_AGENT_TOKEN)%')]
        private readonly string $token,
    ) {
    }

    public function isConfigured(): bool
    {
        return '' !== $this->webhookUrl;
    }

    public function queue(string $tenant, int $taskId, string $status, string $taskType): void
    {
        if ($this->isConfigured()) {
            $this->pending[] = ['tenant' => $tenant, 'task_id' => $taskId, 'status' => $status, 'task_type' => $taskType];
        }
    }

    #[AsEventListener(KernelEvents::TERMINATE)]
    public function send(): void
    {
        $pending = $this->pending;
        $this->pending = [];
        foreach ($pending as $payload) {
            try {
                $response = $this->httpClient->request('POST', $this->webhookUrl, [
                    'json' => $payload,
                    'headers' => ['X-Internal-Token' => $this->token],
                    'timeout' => 10,
                ]);
                if ($response->getStatusCode() >= 400) {
                    $this->logError($payload, \sprintf('HTTP %d: %s', $response->getStatusCode(), mb_substr($response->getContent(false), 0, 500)));
                }
            } catch (\Throwable $error) {
                $this->logError($payload, $error->getMessage());
            }
        }
    }

    /**
     * @param array{tenant: string, task_id: int, status: string, task_type: string} $payload
     */
    private function logError(array $payload, string $message): void
    {
        $this->connection->executeStatement(
            \sprintf('INSERT INTO %s.agent_errors (task_id, agent, error_message) VALUES (?, ?, ?)', Schema::cf($payload['tenant'])),
            [$payload['task_id'], 'n8n-webhook', $message],
        );
    }
}
