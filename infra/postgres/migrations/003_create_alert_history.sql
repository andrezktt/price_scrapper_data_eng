-- Etapa 5: Idempotent migration for Telegram alert audit & 24h deduplication history.

CREATE TABLE IF NOT EXISTS alert_history (
    id BIGSERIAL PRIMARY KEY,
    product_id VARCHAR(128) NOT NULL,
    wishlist_id BIGINT NULL REFERENCES wishlist(id) ON DELETE SET NULL,
    product_name VARCHAR(255) NOT NULL,
    source VARCHAR(32) NOT NULL CHECK (source IN ('amazon', 'aliexpress')),
    alerted_price NUMERIC(12, 2) NOT NULL CHECK (alerted_price > 0),
    target_price NUMERIC(12, 2) NOT NULL CHECK (target_price > 0),
    avg_price_30d NUMERIC(12, 2) NOT NULL CHECK (avg_price_30d > 0),
    discount_vs_avg_30d_pct NUMERIC(8, 2) NOT NULL,
    trigger_reason VARCHAR(32) NOT NULL CHECK (
        trigger_reason IN ('below_target', 'below_30d_avg_15pct', 'both')
    ),
    message_text TEXT NOT NULL,
    status VARCHAR(16) NOT NULL CHECK (status IN ('sent', 'dry_run', 'failed')),
    telegram_message_id VARCHAR(64) NULL,
    error_message TEXT NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alert_history_product_sent_at
    ON alert_history (product_id, sent_at DESC);

CREATE INDEX IF NOT EXISTS idx_alert_history_status_sent_at
    ON alert_history (status, sent_at DESC);
