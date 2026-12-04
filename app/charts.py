"""Interactive Altair chart builders styled with the minimalist blue-purple palette."""

from __future__ import annotations

from typing import Any


def build_price_history_chart(
    history_df: Any,
    target_price_brl: float | None = None,
    avg_price_30d_brl: float | None = None,
):
    """Build a minimalist layered time-series chart comparing BRL price vs target & 30d avg."""
    import altair as alt
    import pandas as pd

    base = alt.Chart(history_df).encode(
        x=alt.X(
            "collected_at:T",
            title=None,
            axis=alt.Axis(format="%d/%m %H:%M", labelColor="#64748B", tickColor="#E2E6F5", domainColor="#E2E6F5"),
        ),
    )

    price_area = base.mark_area(
        line={"color": "#5B5CE6", "strokeWidth": 2.5},
        color=alt.Gradient(
            gradient="linear",
            stops=[
                alt.GradientStop(color="rgba(91, 92, 230, 0.22)", offset=0),
                alt.GradientStop(color="rgba(91, 92, 230, 0.01)", offset=1),
            ],
            x1=1,
            x2=1,
            y1=1,
            y2=0,
        ),
    ).encode(
        y=alt.Y(
            "price_brl:Q",
            title="Preço (R$)",
            scale=alt.Scale(zero=False),
            axis=alt.Axis(
                labelColor="#64748B",
                titleColor="#64748B",
                gridColor="#EEF0FA",
                domainColor="#E2E6F5",
                tickColor="#E2E6F5",
            ),
        ),
    )

    price_points = base.mark_circle(color="#4338CA", size=65, opacity=0.95).encode(
        y=alt.Y("price_brl:Q", scale=alt.Scale(zero=False)),
        tooltip=[
            alt.Tooltip("collected_at:T", title="Coletado em", format="%d/%m/%Y %H:%M"),
            alt.Tooltip("price_brl:Q", title="Preço (R$)", format=",.2f"),
            alt.Tooltip("original_currency:N", title="Moeda"),
            alt.Tooltip("scraper_mode:N", title="Modo"),
        ],
    )

    layers = [price_area, price_points]

    ref_rows = []
    if target_price_brl is not None and target_price_brl > 0:
        ref_rows.append(
            {
                "label": f"Preço-alvo (R$ {target_price_brl:,.2f})",
                "value": float(target_price_brl),
                "color": "#10B981",
            }
        )
    if avg_price_30d_brl is not None and avg_price_30d_brl > 0:
        ref_rows.append(
            {
                "label": f"Média 30d (R$ {avg_price_30d_brl:,.2f})",
                "value": float(avg_price_30d_brl),
                "color": "#7C3AED",
            }
        )

    if ref_rows:
        ref_df = pd.DataFrame(ref_rows)
        ref_rules = (
            alt.Chart(ref_df)
            .mark_rule(strokeDash=[6, 4], strokeWidth=1.8)
            .encode(
                y="value:Q",
                color=alt.Color(
                    "label:N",
                    title=None,
                    scale=alt.Scale(
                        domain=[r["label"] for r in ref_rows],
                        range=[r["color"] for r in ref_rows],
                    ),
                    legend=alt.Legend(orient="top", labelColor="#475569"),
                ),
                tooltip=[
                    alt.Tooltip("label:N", title="Referência"),
                    alt.Tooltip("value:Q", title="Valor (R$)", format=",.2f"),
                ],
            )
        )
        layers.append(ref_rules)

    return (
        alt.layer(*layers)
        .properties(height=360, background="transparent")
        .configure_view(strokeWidth=0)
        .interactive()
    )


def build_discount_comparison_chart(promos_df: Any):
    """Build a minimalist horizontal bar chart showing % discount vs 30d avg."""
    import altair as alt
    import pandas as pd

    bars = (
        alt.Chart(promos_df)
        .mark_bar(cornerRadiusTopRight=5, cornerRadiusBottomRight=5, height=24)
        .encode(
            y=alt.Y(
                "product_name:N",
                sort="-x",
                title=None,
                axis=alt.Axis(labelColor="#1E1B4B", domainColor="#E2E6F5", tickSize=0, labelPadding=8),
            ),
            x=alt.X(
                "discount_vs_avg_30d_pct:Q",
                title="Desconto vs. média 30d (%)",
                axis=alt.Axis(
                    labelColor="#64748B",
                    titleColor="#64748B",
                    gridColor="#EEF0FA",
                    domainColor="#E2E6F5",
                ),
            ),
            color=alt.condition(
                alt.datum.is_promo_opportunity,
                alt.value("#5B5CE6"),
                alt.value("#C7D2FE"),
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

    threshold_df = pd.DataFrame([{"threshold": 15.0}])
    threshold_rule = (
        alt.Chart(threshold_df)
        .mark_rule(color="#7C3AED", strokeDash=[5, 4], strokeWidth=1.8)
        .encode(x="threshold:Q")
    )

    return (
        alt.layer(bars, threshold_rule)
        .properties(height=max(180, 46 * len(promos_df)), background="transparent")
        .configure_view(strokeWidth=0)
    )
