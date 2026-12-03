-- =============================================================================
-- PostgreSQL Initialization Script (Price Scrapper Data Engineering)
-- Creates dedicated databases for Airflow metadata and the Price Monitor app.
-- Executed automatically on first container startup (/docker-entrypoint-initdb.d).
-- =============================================================================

CREATE DATABASE airflow;
CREATE DATABASE price_monitor;
