CREATE TABLE IF NOT EXISTS task_results (
    task_id VARCHAR PRIMARY KEY,
    user_id VARCHAR,
    trace_back TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    modified_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    result BYTEA
);

-- デバイスへの書き込みの記録（shared/models.py の FlashLog）
CREATE TABLE IF NOT EXISTS flash_logs (
    id SERIAL PRIMARY KEY,
    task_id VARCHAR NOT NULL,
    event VARCHAR NOT NULL,
    detail VARCHAR,
    elapsed_ms INTEGER,
    user_agent VARCHAR,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_flash_logs_task_id ON flash_logs (task_id);
