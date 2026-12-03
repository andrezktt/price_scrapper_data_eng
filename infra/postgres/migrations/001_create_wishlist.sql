-- =============================================================================
-- Migration 001: Create wishlist table in price_monitor database
-- Idempotent DDL safe to execute on fresh or existing PostgreSQL volumes.
-- =============================================================================

CREATE TABLE IF NOT EXISTS wishlist (
    id BIGSERIAL PRIMARY KEY,
    product_name VARCHAR(255) NOT NULL,
    source VARCHAR(32) NOT NULL CHECK (source IN ('amazon', 'aliexpress')),
    external_product_id VARCHAR(128),
    url TEXT NOT NULL UNIQUE,
    target_price NUMERIC(12, 2) NOT NULL CHECK (target_price > 0),
    currency VARCHAR(3) NOT NULL DEFAULT 'BRL' CHECK (currency IN ('BRL', 'USD')),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_wishlist_active_source
    ON wishlist (source)
    WHERE active = TRUE;

CREATE OR REPLACE FUNCTION set_wishlist_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_wishlist_updated_at ON wishlist;
CREATE TRIGGER trg_wishlist_updated_at
    BEFORE UPDATE ON wishlist
    FOR EACH ROW
    EXECUTE FUNCTION set_wishlist_updated_at();
