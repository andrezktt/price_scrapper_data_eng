-- =============================================================================
-- Migration 002: Create Gold curated serving tables in price_monitor database
-- Idempotent DDL preserving primary keys, constraints, and analytical indexes.
-- =============================================================================

CREATE TABLE IF NOT EXISTS dim_products (
    product_id VARCHAR(160) PRIMARY KEY,
    wishlist_id BIGINT NOT NULL,
    source VARCHAR(32) NOT NULL CHECK (source IN ('amazon', 'aliexpress')),
    external_product_id VARCHAR(128),
    product_name VARCHAR(255) NOT NULL,
    latest_scraped_title TEXT,
    url TEXT NOT NULL,
    target_price_brl NUMERIC(12, 2) NOT NULL CHECK (target_price_brl > 0),
    target_price_original NUMERIC(12, 2) NOT NULL CHECK (target_price_original > 0),
    target_currency VARCHAR(3) NOT NULL CHECK (target_currency IN ('BRL', 'USD')),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_dim_products_source_active
    ON dim_products (source, active);

CREATE TABLE IF NOT EXISTS fact_price_history (
    event_id VARCHAR(64) PRIMARY KEY,
    product_id VARCHAR(160) NOT NULL,
    wishlist_id BIGINT NOT NULL,
    source VARCHAR(32) NOT NULL CHECK (source IN ('amazon', 'aliexpress')),
    price_brl NUMERIC(12, 2) NOT NULL CHECK (price_brl > 0),
    original_price NUMERIC(12, 2) NOT NULL CHECK (original_price > 0),
    original_currency VARCHAR(3) NOT NULL CHECK (original_currency IN ('BRL', 'USD')),
    fx_rate_to_brl NUMERIC(10, 4) NOT NULL CHECK (fx_rate_to_brl > 0),
    availability_text TEXT,
    scraper_mode VARCHAR(32),
    collected_at TIMESTAMPTZ NOT NULL,
    dt DATE NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_fact_price_history_product_collected
    ON fact_price_history (product_id, collected_at DESC);

CREATE INDEX IF NOT EXISTS idx_fact_price_history_dt
    ON fact_price_history (dt);

CREATE TABLE IF NOT EXISTS gold_promo_opportunities (
    product_id VARCHAR(160) PRIMARY KEY,
    wishlist_id BIGINT NOT NULL,
    product_name VARCHAR(255) NOT NULL,
    source VARCHAR(32) NOT NULL CHECK (source IN ('amazon', 'aliexpress')),
    external_product_id VARCHAR(128),
    url TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    current_price_brl NUMERIC(12, 2) NOT NULL CHECK (current_price_brl > 0),
    target_price_brl NUMERIC(12, 2) NOT NULL CHECK (target_price_brl > 0),
    avg_price_30d_brl NUMERIC(12, 2) NOT NULL CHECK (avg_price_30d_brl > 0),
    min_price_historical_brl NUMERIC(12, 2) NOT NULL CHECK (min_price_historical_brl > 0),
    max_price_historical_brl NUMERIC(12, 2) NOT NULL CHECK (max_price_historical_brl > 0),
    samples_30d INTEGER NOT NULL DEFAULT 1,
    discount_vs_avg_30d_pct NUMERIC(8, 2) NOT NULL,
    discount_vs_target_pct NUMERIC(8, 2) NOT NULL,
    is_below_target BOOLEAN NOT NULL DEFAULT FALSE,
    is_15pct_below_avg_30d BOOLEAN NOT NULL DEFAULT FALSE,
    is_promo_opportunity BOOLEAN NOT NULL DEFAULT FALSE,
    last_collected_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_gold_promo_opportunities_flag
    ON gold_promo_opportunities (is_promo_opportunity, active);
