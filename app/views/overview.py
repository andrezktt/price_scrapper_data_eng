"""Overview & Promo Opportunities view consuming Gold tables in PostgreSQL."""

from __future__ import annotations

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
        trigger_text = " + ".join(triggers) if triggers else "Monitorando"

        data.append(
            {
                "Promoção": "🔥 Sim" if r.is_promo_opportunity else "—",
                "Produto": r.product_name,
                "Loja": r.source.capitalize(),
                "Preço Atual": format_brl(r.current_price_brl),
                "Preço-Alvo": format_brl(r.target_price_brl),
                "Média 30d": format_brl(r.avg_price_30d_brl),
                "Menor Histórico": format_brl(r.min_price_historical_brl),
                "Desc. vs. Média 30d": format_pct(r.discount_vs_avg_30d_pct),
                "Gatilho": trigger_text,
                "Amostras 30d": r.samples_30d,
                "Última Coleta": (
                    r.last_collected_at.strftime("%d/%m/%Y %H:%M") if r.last_collected_at else "-"
                ),
                "URL": r.url,
            }
        )
    return pd.DataFrame(data)


def render_overview(analytics_repo: AnalyticsRepository) -> None:
    st.title("📊 Visão Geral & Oportunidades de Promoção")
    st.caption(
        "Indicadores consolidados da camada Gold (`gold_promo_opportunities`, `fact_price_history` e `alert_history`)."
    )

    kpis = analytics_repo.get_dashboard_kpis()

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Produtos Ativos (Wishlist)", f"{kpis.active_wishlist} / {kpis.total_wishlist}")
    col2.metric("Oportunidades Ativas", kpis.active_promos)
    col3.metric("Coletas Registradas", kpis.total_price_samples)
    col4.metric("Alertas (Últimas 24h)", kpis.alerts_last_24h)

    meta_col1, meta_col2 = st.columns(2)
    meta_col1.caption(
        f"**Maior desconto vs. média 30d:** {format_pct(kpis.best_discount_pct)}"
    )
    last_ts = (
        kpis.last_collection_at.strftime("%d/%m/%Y %H:%M UTC")
        if kpis.last_collection_at
        else "Nenhuma coleta executada ainda"
    )
    meta_col2.caption(f"**Última coleta processada:** {last_ts}")

    st.divider()

    # Filters
    f1, f2, f3, f4 = st.columns([1, 1, 1, 2])
    source_filter = f1.selectbox("Loja", options=["Todas", "amazon", "aliexpress"], index=0, key="ov_src")
    only_promos = f2.checkbox("Somente oportunidades 🔥", value=False, key="ov_only_promos")
    only_active = f3.checkbox("Somente ativos", value=True, key="ov_only_active")
    search = f4.text_input("Buscar produto", placeholder="Nome, ASIN ou Item ID...", key="ov_search")

    rows = analytics_repo.list_promo_opportunities(
        source=None if source_filter == "Todas" else source_filter,
        only_promos=only_promos,
        only_active=only_active,
        search=search,
    )

    if not rows:
        st.info(
            "Nenhum dado disponível na camada Gold para os filtros atuais. "
            "Execute o pipeline pelo Airflow (ou jobs PySpark) para popular `gold_promo_opportunities`."
        )
        return

    # Highlight cards for active promo opportunities
    active_deals = [r for r in rows if r.is_promo_opportunity]
    if active_deals:
        st.subheader("🔥 Destaques em Promoção")
        cols = st.columns(min(3, len(active_deals)))
        for idx, deal in enumerate(active_deals[:3]):
            with cols[idx]:
                with st.container(border=True):
                    st.markdown(f"**{deal.product_name}**")
                    st.caption(f"Loja: {deal.source.capitalize()} | ID: `{deal.external_product_id or deal.product_id}`")
                    st.metric(
                        label="Preço Atual",
                        value=format_brl(deal.current_price_brl),
                        delta=f"{format_pct(deal.discount_vs_avg_30d_pct)} vs. média 30d",
                    )
                    st.caption(
                        f"Alvo: {format_brl(deal.target_price_brl)} • Menor histórico: {format_brl(deal.min_price_historical_brl)}"
                    )
                    st.link_button("Abrir oferta ↗", deal.url, use_container_width=True)

    st.subheader("📋 Tabela Analítica (`gold_promo_opportunities`)")
    display_df = _promos_to_display_df(rows)
    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "URL": st.column_config.LinkColumn("Oferta", display_text="Abrir link"),
        },
    )

    st.divider()
    st.subheader("📉 Desconto Atual vs. Média Móvel de 30 Dias")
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
    st.altair_chart(build_discount_comparison_chart(chart_df), use_container_width=True)
    st.caption("Linha vermelha tracejada indica o gatilho de 15% abaixo da média móvel de 30 dias.")
