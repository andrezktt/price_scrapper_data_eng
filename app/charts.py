"""Interactive Altair chart builders for the Price Scrapper Streamlit dashboard."""

from __future__ import annotations

from typing import Any


def build_price_history_chart(
    history_df: Any,
    target_price_brl: float | None = None,
    avg_price_30d_brl: float | None = None,
):
    """Build a layered time-series chart comparing collected BRL price vs target & 30d rolling avg."""
    import altair as alt
    import pandas as pd

    base = alt.Chart(history_df).encode(
        x=alt.X("collected_at:T", title="Data / Hora da Coleta"),
    )

    price_line = base.mark_line(color="#2563EB", strokeWidth=2.5).encode(
        y=alt.Y("price_brl:Q", title="Preço (R$)", scale=alt.Scale(zero=False)),
    )

    price_points = base.mark_circle(color="#1D4ED8", size=75).encode(
        y=alt.Y("price_brl:Q", scale=alt.Scale(zero=False)),
        tooltip=[
            alt.Tooltip("collected_at:T", title="Coletado em", format="%d/%m/%Y %H:%M"),
            alt.Tooltip("price_brl:Q", title="Preço (R$)", format=",.2f"),
            alt.Tooltip("original_currency:N", title="Moeda Original"),
            alt.Tooltip("scraper_mode:N", title="Modo"),
        ],
    )

    layers = [price_line, price_points]

    ref_rows = []
    if target_price_brl is not None and target_price_brl > 0:
        ref_rows.append({"label": f"Preço-Alvo (R$ {target_price_brl:,.2f})", "value": float(target_price_brl), "color": "#16A34A"})
    if avg_price_30d_brl is not None and avg_price_30d_brl > 0:
        ref_rows.append({"label": f"Média 30d (R$ {avg_price_30d_brl:,.2f})", "value": float(avg_price_30d_brl), "color": "#EA580C"})

    if ref_rows:
        ref_df = pd.DataFrame(ref_rows)
        ref_rules = (
            alt.Chart(ref_df)
            .mark_rule(strokeDash=[6, 4], strokeWidth=2)
            .encode(
                y="value:Q",
                color=alt.Color(
                    "label:N",
                    title="Referências",
                    scale=alt.Scale(
                        domain=[r["label"] for r in ref_rows],
                        range=[r["color"] for r in ref_rows],
                    ),
                ),
                tooltip=[
                    alt.Tooltip("label:N", title="Referência"),
                    alt.Tooltip("value:Q", title="Valor (R$)", format=",.2f"),
                ],
            )
        )
        layers.append(ref_rules)

    return alt.layer(*layers).properties(height=380).interactive()


def build_discount_comparison_chart(promos_df: Any):
    """Build a horizontal bar chart showing % discount vs 30d average with 15% promo threshold."""
    import altair as alt
    import pandas as pd

    bars = (
        alt.Chart(promos_df)
        .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
        .encode(
            y=alt.Y("product_name:N", sort="-x", title="Produto"),
            x=alt.X("discount_vs_avg_30d_pct:Q", title="Desconto vs. Média 30d (%)"),
            color=alt.condition(
                alt.datum.is_promo_opportunity,
                alt.value("#16A34A"),
                alt.value("#64748B"),
            ),
            tooltip=[
                alt.Tooltip("product_name:N", title="Produto"),
                alt.Tooltip("source:N", title="Loja"),
                alt.Tooltip("current_price_brl:Q", title="Preço Atual (R$)", format=",.2f"),
                alt.Tooltip("avg_price_30d_brl:Q", title="Média 30d (R$)", format=",.2f"),
                alt.Tooltip("discount_vs_avg_30d_pct:Q", title="Desconto 30d (%)", format=".2f"),
            ],
        )
    )

    threshold_df = pd.DataFrame([{"threshold": 15.0, "label": "Gatilho 15%"}])
    threshold_rule = (
        alt.Chart(threshold_df)
        .mark_rule(color="#DC2626", strokeDash=[5, 4], strokeWidth=2)
        .encode(x="threshold:Q")
    )

    return alt.layer(bars, threshold_rule).properties(height=max(220, 48 * len(promos_df)))
