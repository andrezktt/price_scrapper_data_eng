"""PostgreSQL connection helper and idempotent SQL migration runner."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "infra" / "postgres" / "migrations"


def get_db_config() -> dict[str, Any]:
    """Read PostgreSQL connection settings from environment variables."""
    return {
        "host": os.environ.get("POSTGRES_HOST", "postgres"),
        "port": int(os.environ.get("POSTGRES_PORT", "5432")),
        "user": os.environ.get("POSTGRES_USER", "price_admin"),
        "password": os.environ.get("POSTGRES_PASSWORD", "change_me_postgres_dev"),
        "dbname": os.environ.get("APP_DB_NAME", "price_monitor"),
    }


def get_connection() -> Any:
    """Open a new psycopg2 connection to the `price_monitor` PostgreSQL database."""
    import psycopg2  # Imported lazily so unit tests without psycopg2 stay lightweight.

    cfg = get_db_config()
    return psycopg2.connect(**cfg)


def resolve_migrations_dir(migrations_dir: Path | None = None) -> Path:
    """Locate SQL migrations directory both on host and inside container."""
    if migrations_dir is not None:
        return migrations_dir
    env_dir = os.environ.get("MIGRATIONS_DIR")
    if env_dir:
        return Path(env_dir)
    return DEFAULT_MIGRATIONS_DIR


def run_migrations(
    conn_factory: Any = get_connection,
    migrations_dir: Path | None = None,
) -> list[str]:
    """Execute all `.sql` migrations in lexical order inside a single transaction."""
    target_dir = resolve_migrations_dir(migrations_dir)
    if not target_dir.exists():
        raise FileNotFoundError(f"Diretório de migrações não encontrado: {target_dir}")

    sql_files = sorted(target_dir.glob("*.sql"))
    applied: list[str] = []

    conn = conn_factory()
    try:
        with conn:
            with conn.cursor() as cur:
                for sql_file in sql_files:
                    sql_content = sql_file.read_text(encoding="utf-8")
                    cur.execute(sql_content)
                    applied.append(sql_file.name)
    finally:
        conn.close()

    return applied
