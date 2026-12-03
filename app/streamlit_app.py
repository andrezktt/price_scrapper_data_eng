"""Etapa 2 — Streamlit UI for Wishlist management backed by PostgreSQL."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.db import run_migrations
from app.validators import SUPPORTED_CURRENCIES, ValidationError, build_wishlist_input
from app.wishlist_repository import DuplicateUrlError, ItemNotFoundError, WishlistItem, WishlistRepository


@st.cache_resource
def _bootstrap_database() -> list[str]:
    """Run idempotent SQL migrations once per Streamlit server process."""
    return run_migrations()


def _format_currency(value: float, currency: str) -> str:
    symbol = "R$" if currency == "BRL" else "US$"
    return f"{symbol} {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _items_to_dataframe(items: list[WishlistItem]) -> pd.DataFrame:
    rows = []
    for item in items:
        rows.append(
            {
                "ID": item.id,
                "Produto": item.product_name,
                "Loja": item.source.capitalize(),
                "ID Externo": item.external_product_id or "-",
                "Preço-Alvo": _format_currency(float(item.target_price), item.currency),
                "Moeda": item.currency,
                "Status": "Ativo" if item.active else "Inativo",
                "URL": item.url,
                "Atualizado em": (
                    item.updated_at.strftime("%Y-%m-%d %H:%M") if item.updated_at else "-"
                ),
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    st.set_page_config(
        page_title="Price Scrapper — Wishlist",
        page_icon="🛒",
        layout="wide",
    )

    st.title("🛒 Price Scrapper — Gestão da Wishlist")
    st.caption(
        "Cadastre e gerencie URLs da Amazon e AliExpress que serão monitoradas pelo pipeline de preços."
    )

    try:
        _bootstrap_database()
    except Exception as exc:
        st.error(f"Erro ao conectar/migrar o PostgreSQL (`price_monitor`): {exc}")
        st.stop()

    repo = WishlistRepository()

    # Load all items once for top-level KPI metrics
    all_items = repo.list_items()
    total_count = len(all_items)
    active_count = sum(1 for i in all_items if i.active)
    amazon_count = sum(1 for i in all_items if i.source == "amazon")
    aliexpress_count = sum(1 for i in all_items if i.source == "aliexpress")

    kpi1, kpi2, kpi3, kpi4 = st.columns(4)
    kpi1.metric("Total na Wishlist", total_count)
    kpi2.metric("Ativos (Monitorados)", active_count)
    kpi3.metric("Amazon", amazon_count)
    kpi4.metric("AliExpress", aliexpress_count)

    st.divider()

    # -------------------------------------------------------------------------
    # Section 1: Create new product entry
    # -------------------------------------------------------------------------
    with st.expander("➕ Adicionar novo produto à Wishlist", expanded=(total_count == 0)):
        with st.form("create_wishlist_form", clear_on_submit=True):
            col_name, col_url = st.columns([1, 2])
            product_name = col_name.text_input(
                "Nome do Produto *",
                placeholder="Ex.: Kindle Paperwhite 16GB",
                max_chars=255,
            )
            url = col_url.text_input(
                "URL do Produto (Amazon ou AliExpress) *",
                placeholder="https://www.amazon.com.br/dp/B09TMN58KL",
            )

            col_price, col_curr, col_active = st.columns([1, 1, 1])
            target_price = col_price.number_input(
                "Preço-Alvo *",
                min_value=0.01,
                step=10.0,
                value=100.00,
                format="%.2f",
            )
            currency = col_curr.selectbox("Moeda", options=list(SUPPORTED_CURRENCIES), index=0)
            active = col_active.checkbox("Monitoramento Ativo", value=True)

            submitted = st.form_submit_button("Cadastrar Produto", type="primary")
            if submitted:
                try:
                    payload = build_wishlist_input(
                        product_name=product_name,
                        url=url,
                        target_price=target_price,
                        currency=currency,
                        active=active,
                    )
                    created = repo.create_item(payload)
                    ext_info = (
                        f" | ID detectado: `{created.external_product_id}`"
                        if created.external_product_id
                        else ""
                    )
                    st.success(
                        f"Produto **{created.product_name}** cadastrado com sucesso "
                        f"(loja: `{created.source}`{ext_info})."
                    )
                    st.rerun()
                except (ValidationError, DuplicateUrlError) as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"Erro inesperado ao cadastrar produto: {exc}")

    # -------------------------------------------------------------------------
    # Section 2: Filter & list items
    # -------------------------------------------------------------------------
    st.subheader("📋 Produtos Cadastrados")

    f_col1, f_col2, f_col3 = st.columns([1, 1, 2])
    source_filter = f_col1.selectbox("Loja", options=["Todas", "amazon", "aliexpress"], index=0)
    status_filter = f_col2.selectbox("Status", options=["Todos", "Ativos", "Inativos"], index=0)
    search_query = f_col3.text_input(
        "Buscar",
        placeholder="Filtrar por nome, ASIN/Item ID ou URL...",
    )

    active_only: bool | None = None
    if status_filter == "Ativos":
        active_only = True
    elif status_filter == "Inativos":
        active_only = False

    filtered_items = repo.list_items(
        source=None if source_filter == "Todas" else source_filter,
        active_only=active_only,
        search=search_query,
    )

    if not filtered_items:
        st.info("Nenhum produto encontrado para os filtros atuais.")
        return

    df = _items_to_dataframe(filtered_items)
    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "URL": st.column_config.LinkColumn("URL", display_text="Abrir link"),
        },
    )

    st.divider()

    # -------------------------------------------------------------------------
    # Section 3: Edit / Toggle / Delete selected item
    # -------------------------------------------------------------------------
    st.subheader("✏️ Editar ou Remover Produto")

    option_map = {
        f"#{item.id} — {item.product_name} ({item.source}) [{'Ativo' if item.active else 'Inativo'}]": item
        for item in filtered_items
    }
    selected_label = st.selectbox("Selecione o produto", options=list(option_map.keys()))
    selected_item = option_map[selected_label]

    with st.form(f"edit_item_form_{selected_item.id}"):
        e_col1, e_col2, e_col3, e_col4 = st.columns([2, 1, 1, 1])
        edit_name = e_col1.text_input("Nome do Produto", value=selected_item.product_name, max_chars=255)
        edit_price = e_col2.number_input(
            "Novo Preço-Alvo",
            min_value=0.01,
            step=10.0,
            value=float(selected_item.target_price),
            format="%.2f",
        )
        edit_currency = e_col3.selectbox(
            "Moeda",
            options=list(SUPPORTED_CURRENCIES),
            index=list(SUPPORTED_CURRENCIES).index(selected_item.currency),
        )
        edit_active = e_col4.checkbox("Ativo", value=selected_item.active)

        save_btn = st.form_submit_button("Salvar Alterações", type="primary")
        if save_btn:
            try:
                updated = repo.update_item(
                    item_id=selected_item.id,
                    product_name=edit_name,
                    target_price=edit_price,
                    currency=edit_currency,
                    active=edit_active,
                )
                st.success(f"Produto #{updated.id} atualizado com sucesso.")
                st.rerun()
            except (ValidationError, ItemNotFoundError) as exc:
                st.error(str(exc))

    act_col1, act_col2 = st.columns([1, 2])
    toggle_label = "⏸️ Desativar monitoramento" if selected_item.active else "▶️ Reativar monitoramento"
    if act_col1.button(toggle_label, use_container_width=True):
        repo.toggle_active(selected_item.id, not selected_item.active)
        st.rerun()

    with act_col2.expander("🗑️ Zona de Exclusão"):
        confirm_delete = st.checkbox(
            f"Confirmo remover permanentemente o produto #{selected_item.id} ({selected_item.product_name}).",
            key=f"confirm_del_{selected_item.id}",
        )
        if st.button("Excluir Produto", type="secondary", disabled=not confirm_delete):
            deleted = repo.delete_item(selected_item.id)
            if deleted:
                st.warning(f"Produto #{selected_item.id} removido da wishlist.")
                st.rerun()
            else:
                st.error("Produto não encontrado para exclusão.")


if __name__ == "__main__":
    main()
