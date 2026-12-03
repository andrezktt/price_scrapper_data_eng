"""Repository layer for CRUD operations on the PostgreSQL `wishlist` table."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable

from app.db import get_connection
from app.validators import (
    WishlistInput,
    parse_target_price,
    validate_currency,
    validate_product_name,
)

_SELECT_COLUMNS = """
    id,
    product_name,
    source,
    external_product_id,
    url,
    target_price,
    currency,
    active,
    created_at,
    updated_at
"""


class DuplicateUrlError(Exception):
    """Raised when trying to insert a product URL that already exists in `wishlist`."""


class ItemNotFoundError(Exception):
    """Raised when an update/toggle targets a non-existent `wishlist` record."""


@dataclass(frozen=True)
class WishlistItem:
    """Domain representation of a row in the `wishlist` table."""

    id: int
    product_name: str
    source: str
    external_product_id: str | None
    url: str
    target_price: Decimal
    currency: str
    active: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @classmethod
    def from_row(cls, row: tuple[Any, ...]) -> "WishlistItem":
        return cls(
            id=int(row[0]),
            product_name=str(row[1]),
            source=str(row[2]),
            external_product_id=row[3],
            url=str(row[4]),
            target_price=Decimal(str(row[5])),
            currency=str(row[6]),
            active=bool(row[7]),
            created_at=row[8],
            updated_at=row[9],
        )


class WishlistRepository:
    """Encapsulates SQL CRUD operations against the `wishlist` table."""

    def __init__(self, conn_factory: Callable[[], Any] = get_connection) -> None:
        self._conn_factory = conn_factory

    def list_items(
        self,
        source: str | None = None,
        active_only: bool | None = None,
        search: str | None = None,
    ) -> list[WishlistItem]:
        clauses: list[str] = []
        params: list[Any] = []

        if source and source.lower() != "todas":
            clauses.append("source = %s")
            params.append(source.lower())

        if active_only is True:
            clauses.append("active = TRUE")
        elif active_only is False:
            clauses.append("active = FALSE")

        if search and search.strip():
            like_pattern = f"%{search.strip()}%"
            clauses.append(
                "(product_name ILIKE %s OR url ILIKE %s OR COALESCE(external_product_id, '') ILIKE %s)"
            )
            params.extend([like_pattern, like_pattern, like_pattern])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT {_SELECT_COLUMNS}
            FROM wishlist
            {where_sql}
            ORDER BY active DESC, updated_at DESC, id DESC;
        """

        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(query, tuple(params))
                rows = cur.fetchall()
                return [WishlistItem.from_row(row) for row in rows]
        finally:
            conn.close()

    def get_item(self, item_id: int) -> WishlistItem | None:
        query = f"SELECT {_SELECT_COLUMNS} FROM wishlist WHERE id = %s;"
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(query, (item_id,))
                row = cur.fetchone()
                return WishlistItem.from_row(row) if row else None
        finally:
            conn.close()

    def create_item(self, data: WishlistInput) -> WishlistItem:
        query = f"""
            INSERT INTO wishlist (
                product_name,
                source,
                external_product_id,
                url,
                target_price,
                currency,
                active
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING {_SELECT_COLUMNS};
        """
        conn = self._conn_factory()
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(
                        query,
                        (
                            data.product_name,
                            data.source,
                            data.external_product_id,
                            data.url,
                            data.target_price,
                            data.currency,
                            data.active,
                        ),
                    )
                    row = cur.fetchone()
                    return WishlistItem.from_row(row)
        except Exception as exc:
            if getattr(exc, "pgcode", None) == "23505":
                raise DuplicateUrlError(
                    f"Esta URL já está cadastrada na wishlist: {data.url}"
                ) from exc
            raise
        finally:
            conn.close()

    def update_item(
        self,
        item_id: int,
        product_name: str,
        target_price: Decimal | int | float | str,
        currency: str,
        active: bool,
    ) -> WishlistItem:
        clean_name = validate_product_name(product_name)
        clean_price = parse_target_price(target_price)
        clean_currency = validate_currency(currency)

        query = f"""
            UPDATE wishlist
            SET product_name = %s,
                target_price = %s,
                currency = %s,
                active = %s
            WHERE id = %s
            RETURNING {_SELECT_COLUMNS};
        """
        conn = self._conn_factory()
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(
                        query,
                        (clean_name, clean_price, clean_currency, bool(active), item_id),
                    )
                    row = cur.fetchone()
                    if row is None:
                        raise ItemNotFoundError(f"Produto id={item_id} não encontrado na wishlist.")
                    return WishlistItem.from_row(row)
        finally:
            conn.close()

    def toggle_active(self, item_id: int, active: bool) -> WishlistItem:
        query = f"""
            UPDATE wishlist
            SET active = %s
            WHERE id = %s
            RETURNING {_SELECT_COLUMNS};
        """
        conn = self._conn_factory()
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(query, (bool(active), item_id))
                    row = cur.fetchone()
                    if row is None:
                        raise ItemNotFoundError(f"Produto id={item_id} não encontrado na wishlist.")
                    return WishlistItem.from_row(row)
        finally:
            conn.close()

    def delete_item(self, item_id: int) -> bool:
        query = "DELETE FROM wishlist WHERE id = %s;"
        conn = self._conn_factory()
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(query, (item_id,))
                    return cur.rowcount > 0
        finally:
            conn.close()
