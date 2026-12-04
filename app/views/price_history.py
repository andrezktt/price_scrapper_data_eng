"""Price History time-series view comparing collected prices vs target and 30d average."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.analytics_repository import AnalyticsRepository, format_brl, format_currency
from app.charts import build_price_history_chart


def render_price_history(analytics_repo: AnalyticsRepository) -> None:
    st.title("📈 Histórico de Preços")
    st.caption(
        "Série temporal da tabela `fact_price_history` comparada ao preço-alvo e média móvel de 30 dias."
    )

    products = analytics_repo.list_products_for_history()
    if not products:
        st.info(
            "Nenhum produto sincronizado na tabela `dim_products`. "
            "Cadastre produtos na Wishlist e execute o pipeline para visualizar o histórico."
        )
        return

    c1, c2 = st.columns([3, 1])
    product_labels = {
        f"{p['product_name']} ({p['source'].capitalize()}) — {p['sample_count']} coleta(s)": p
        for p in products
    }
    selected_label = c1.selectbox("Produto", options=list(product_labels.keys()), key="ph_prod")
    selected = product_labels[selected_label]

    period_options = {
        "Últimos 7 dias": 7,
        "Últimos 30 dias": 30,
        "Últimos 90 dias": 90,
        "Todo o período": None,
    }
    period_label = c2.selectbox("Período", options=list(period_options.keys()), index=1, key="ph_period")
    days = period_options[period_label]

    # Product summary KPIs
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Preço Atual", format_brl(selected["current_price_brl"]))
    m2.metric("Preço-Alvo", format_brl(selected["target_price_brl"]))
    m3.metric("Média 30d", format_brl(selected["avg_price_30d_brl"]))
    m4.metric("Menor Histórico", format_brl(selected["min_price_historical_brl"]))
    m5.metric("Maior Histórico", format_brl(selected["max_price_historical_brl"]))

    st.link_button("Abrir página do produto ↗", selected["url"])

    history = analytics_repo.get_price_history(product_id=selected["product_id"], days=days)
    if not history:
        st.warning("Ainda não há coletas válidas registradas para este produto no período selecionado.")
        return

    chart_df = pd.DataFrame(
        [
            {
                "collected_at": h.collected_at,
                "price_brl": float(h.price_brl),
                "original_price": float(h.original_price),
                "original_currency": h.original_currency,
                "fx_rate_to_brl": float(h.fx_rate_to_brl),
                "scraper_mode": h.scraper_mode or "-",
                "availability_text": h.availability_text or "-",
            }
            for h in history
        ]
    )

    st.altair_chart(
        build_price_history_chart(
            history_df=chart_df,
            target_price_brl=float(selected["target_price_brl"]),
            avg_price_30d_brl=(
                float(selected["avg_price_30d_brl"]) if selected["avg_price_30d_brl"] is not None else None
            ),
        ),
        use_container_width=True,
    )

    st.subheader("🧾 Registros Detalhados de Coleta")
    table_df = pd.DataFrame(
        [
            {
                "Coletado em": h.collected_at.strftime("%d/%m/%Y %H:%M:%S"),
                "Preço (BRL)": format_brl(h.price_brl),
                "Preço Original": format_currency(h.original_price, h.original_currency),
                "Moeda": h.original_currency,
                "Câmbio (USD→BRL)": f"{float(h.fx_rate_to_brl):.4f}",
                "Modo": h.scraper_mode or "-",
                "Disponibilidade": h.availability_text or "-",
                "Event ID": h.event_id,
            }
            for h in reversed(history)
        ]
    )
    st.dataframe(table_df, use_container_width=True, hide_index=True)
