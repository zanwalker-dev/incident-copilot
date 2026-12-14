-- Fila de jobs de diagnóstico (design, seção 5.2).
CREATE TABLE jobs (
    id bigserial PRIMARY KEY,
    repo text NOT NULL,
    run_id bigint NOT NULL,
    run_attempt integer NOT NULL,
    head_sha text NOT NULL,
    source text NOT NULL CHECK (source IN ('webhook', 'recovery')),
    delivery_id text,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'done', 'dead')),
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL,
    available_at timestamptz NOT NULL DEFAULT now(),
    claimed_at timestamptz,
    lease_until timestamptz,
    worker_id text,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (repo, run_id, run_attempt)
);

CREATE INDEX jobs_status_available_at_idx ON jobs (status, available_at);
