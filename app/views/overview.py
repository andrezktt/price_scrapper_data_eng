"""Minimalist Overview & Promo Opportunities view consuming Gold tables in PostgreSQL."""

from __future__ import annotations

import html
import pandas as pd
import streamlit as st

from app.analytics_repository import (
    AnalyticsRepository,
    GoldPromoRow,
    format_brl,
    format_pct,
)
from app.charts import build_discount_comparison_chart


def _promos_to_display_df(rows: list[GoldPromoRow]) -> pd.DataFrame:
    data = []
    for r in rows:
        triggers = []
        if r.is_below_target:
            triggers.append("Abaixo do alvo")
        if r.is_15pct_below_avg_30d:
            triggers.append("≥15% abaixo média 30d")
        trigger_text = " · ".join(triggers) if triggers else "Monitorando"

        data.append(
            {
                "Status": "Em promoção" if r.is_promo_opportunity else "Monitorando",
                "Produto": r.product_name,
                "Loja": r.source.capitalize(),
                "Preço Atual": format_brl(r.current_price_brl),
                "Preço-Alvo": format_brl(r.target_price_brl),
                "Média 30d": format_brl(r.avg_price_30d_brl),
                "Menor Histórico": format_brl(r.min_price_historical_brl),
                "Desc. 30d": format_pct(r.discount_vs_avg_30d_pct),
                "Gatilho": trigger_text,
                "Última Coleta": (
                    r.last_collected_at.strftime("%d/%m/%Y %H:%M") if r.last_collected_at else "—"
                ),
                "URL": r.url,
            }
        )
    return pd.DataFrame(data)


def _render_deal_card(deal: GoldPromoRow) -> None:
    safe_name = html.escape(deal.product_name)
    safe_store = html.escape(deal.source.capitalize())
    safe_url = html.escape(deal.url, quote=True)
    price_text = html.escape(format_brl(deal.current_price_brl))
    delta_text = html.escape(f"{format_pct(deal.discount_vs_avg_30d_pct)} vs. média 30d")
    meta_text = html.escape(
        f"Alvo: {format_brl(deal.target_price_brl)}  ·  Mínimo histórico: {format_brl(deal.min_price_historical_brl)}"
    )

    st.markdown(
        f"""
        <div class="ps-deal-card">
            <span class="ps-badge">{safe_store} · Em promoção</span>
            <div class="ps-deal-title">{safe_name}</div>
            <div class="ps-deal-price">{price_text}</div>
            <div class="ps-deal-delta">{delta_text}</div>
            <div class="ps-deal-meta">{meta_text}</div>
            <a class="ps-deal-link" href="{safe_url}" target="_blank" rel="noopener noreferrer">Abrir oferta ↗</a>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_overview(analytics_repo: AnalyticsRepository, theme_mode: str = "dark") -> None:
    st.title("Visão Geral")
    kpis = analytics_repo.get_dashboard_kpis()
    last_ts = (
        kpis.last_collection_at.strftime("%d/%m/%Y %H:%M UTC")
        if kpis.last_collection_at
        else "Sem coletas registradas"
    )
    st.caption(f"Resumo dos produtos monitorados e oportunidades ativas · Última coleta: {last_ts}")

    col1, col2, col3, col4 = st.columns(4, gap="medium")
    col1.metric("Monitorados", f"{kpis.active_wishlist} / {kpis.total_wishlist}")
    col2.metric("Oportunidades", kpis.active_promos)
    col3.metric("Coletas", kpis.total_price_samples)
    col4.metric("Alertas (24h)", kpis.alerts_last_24h)

    st.divider()

    f1, f2, f3, f4 = st.columns([1.2, 1.3, 1.1, 2.4], gap="medium", vertical_alignment="bottom")
    source_filter = f1.selectbox("Loja", options=["Todas", "amazon", "aliexpress"], index=0, key="ov_src")
    only_promos = f2.checkbox("Somente oportunidades", value=False, key="ov_only_promos")
    only_active = f3.checkbox("Somente ativos", value=True, key="ov_only_active")
    search = f4.text_input("Buscar", placeholder="Produto, ASIN ou Item ID...", key="ov_search")

    rows = analytics_repo.list_promo_opportunities(
        source=None if source_filter == "Todas" else source_filter,
        only_promos=only_promos,
        only_active=only_active,
        search=search,
    )

    if not rows:
        st.info("Nenhum dado encontrado para os filtros atuais. Execute o pipeline para popular a camada Gold.")
        return

    active_deals = [r for r in rows if r.is_promo_opportunity]
    if active_deals:
        st.subheader("Oportunidades em destaque")
        cols = st.columns(min(3, len(active_deals)), gap="medium")
        for idx, deal in enumerate(active_deals[:3]):
            with cols[idx]:
                _render_deal_card(deal)

    st.subheader("Produtos acompanhados")
    display_df = _promos_to_display_df(rows)
    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "URL": st.column_config.LinkColumn("Oferta", display_text="Abrir"),
        },
    )

    st.subheader("Desconto em relação à média de 30 dias")
    chart_df = pd.DataFrame(
        [
            {
                "product_name": r.product_name,
                "source": r.source.capitalize(),
                "current_price_brl": float(r.current_price_brl),
                "avg_price_30d_brl": float(r.avg_price_30d_brl),
                "discount_vs_avg_30d_pct": float(r.discount_vs_avg_30d_pct),
                "is_promo_opportunity": r.is_promo_opportunity,
            }
            for r in rows
        ]
    )
    st.altair_chart(build_discount_comparison_chart(chart_df, theme_mode=theme_mode), use_container_width=True)
    st.caption("Linha tracejada violeta indica o gatilho de 15% abaixo da média móvel de 30 dias.")
