# ADR 0001: fila de jobs no próprio Postgres

## Contexto

O receptor de webhooks do GitHub precisa entregar falhas de CI a um worker que
chama LLMs gratuitos, lentos e com cota. O volume é baixo (dezenas de falhas
por dia) e o projeto já depende do Postgres para guardar diagnósticos. Os
requisitos: não perder falhas se o processo cair, não processar a mesma falha
duas vezes ao mesmo tempo, repetir com espera crescente e não deixar um job
que derruba o worker voltar para sempre.

## Decisão

A fila é a tabela `jobs` no Postgres, atrás da interface `JobQueue`
(`enqueue`, `claim`, `ack`, `fail`, `release`):

- `claim` usa `FOR UPDATE SKIP LOCKED`, então workers concorrentes nunca pegam o mesmo job.
- O lease (`lease_until`, 600 s) devolve à fila o job de um worker morto; vencido o limite de `max_attempts`, o job vira `dead` com "lease vencido".
- `fail` aplica backoff de 1, 5 e 25 min e termina em `dead`.
- `release` devolve o job sem contar tentativa (cota esgotada, SIGTERM).
- A idempotência vem de `UNIQUE (repo, run_id, run_attempt)`.

Uma implementação em memória cumpre os mesmos testes de contrato, que também
rodam no Postgres.

## Quando trocaria

- Kafka: se o volume passasse de milhares de eventos por segundo, ou se vários consumidores independentes precisassem reler o histórico de eventos.
- RabbitMQ: se houvesse roteamento complexo entre filas, prioridades ou vários tipos de worker em serviços separados.
- SQS: se o sistema fosse para a AWS e se quisesse uma fila gerenciada, sem operar banco para isso (com DLQ pronta).

Enquanto o volume for baixo e o Postgres já existir, uma peça a menos para
operar vale mais do que a escala que esses sistemas oferecem.
