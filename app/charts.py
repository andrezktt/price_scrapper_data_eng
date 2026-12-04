"""Interactive Altair chart builders harmonized with Dark & Light blue-purple themes."""

from __future__ import annotations

from typing import Any

from app.theme import get_theme_tokens


def build_price_history_chart(
    history_df: Any,
    target_price_brl: float | None = None,
    avg_price_30d_brl: float | None = None,
    theme_mode: str = "dark",
):
    """Build a crisp layered time-series chart comparing BRL price vs target & 30d avg."""
    import altair as alt
    import pandas as pd

    t = get_theme_tokens(theme_mode)

    base = alt.Chart(history_df).encode(
        x=alt.X(
            "collected_at:T",
            title=None,
            axis=alt.Axis(
                format="%d/%m %H:%M",
                labelColor=t["muted"],
                tickColor=t["border"],
                domainColor=t["border"],
                gridColor=t["chart_grid"],
                labelPadding=8,
            ),
        ),
    )

    y_scale = alt.Scale(zero=False, nice=True, padding=18)

    price_line = base.mark_line(color=t["chart_line"], strokeWidth=2.5).encode(
        y=alt.Y(
            "price_brl:Q",
            title="Preço (R$)",
            scale=y_scale,
            axis=alt.Axis(
                labelColor=t["muted"],
                titleColor=t["muted"],
                gridColor=t["chart_grid"],
                domainColor=t["border"],
                tickColor=t["border"],
                labelPadding=8,
            ),
        ),
    )

    price_points = base.mark_circle(color=t["chart_point"], size=72, opacity=0.95).encode(
        y=alt.Y("price_brl:Q", scale=y_scale),
        tooltip=[
            alt.Tooltip("collected_at:T", title="Coletado em", format="%d/%m/%Y %H:%M"),
            alt.Tooltip("price_brl:Q", title="Preço (R$)", format=",.2f"),
            alt.Tooltip("original_currency:N", title="Moeda"),
            alt.Tooltip("scraper_mode:N", title="Modo"),
        ],
    )

    layers = [price_line, price_points]

    ref_rows = []
    if target_price_brl is not None and target_price_brl > 0:
        ref_rows.append(
            {
                "label": f"Preço-alvo (R$ {target_price_brl:,.2f})",
                "value": float(target_price_brl),
                "color": t["success"],
            }
        )
    if avg_price_30d_brl is not None and avg_price_30d_brl > 0:
        ref_rows.append(
            {
                "label": f"Média 30d (R$ {avg_price_30d_brl:,.2f})",
                "value": float(avg_price_30d_brl),
                "color": t["violet"],
            }
        )

    if ref_rows:
        ref_df = pd.DataFrame(ref_rows)
        ref_rules = (
            alt.Chart(ref_df)
            .mark_rule(strokeDash=[6, 4], strokeWidth=1.8)
            .encode(
                y=alt.Y("value:Q", scale=y_scale),
                color=alt.Color(
                    "label:N",
                    title=None,
                    scale=alt.Scale(
                        domain=[r["label"] for r in ref_rows],
                        range=[r["color"] for r in ref_rows],
                    ),
                    legend=alt.Legend(orient="top", labelColor=t["muted"]),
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
        .properties(height=360, background="transparent", padding={"top": 10, "right": 12, "bottom": 8, "left": 8})
        .configure_view(strokeWidth=0)
        .interactive()
    )


def build_discount_comparison_chart(promos_df: Any, theme_mode: str = "dark"):
    """Build a minimalist horizontal bar chart showing % discount vs 30d avg."""
    import altair as alt
    import pandas as pd

    t = get_theme_tokens(theme_mode)

    bars = (
        alt.Chart(promos_df)
        .mark_bar(cornerRadiusTopRight=5, cornerRadiusBottomRight=5, height=24)
        .encode(
            y=alt.Y(
                "product_name:N",
                sort="-x",
                title=None,
                axis=alt.Axis(
                    labelColor=t["text"],
                    domainColor=t["border"],
                    tickSize=0,
                    labelPadding=10,
                    labelLimit=260,
                ),
            ),
            x=alt.X(
                "discount_vs_avg_30d_pct:Q",
                title="Desconto vs. média 30d (%)",
                axis=alt.Axis(
                    labelColor=t["muted"],
                    titleColor=t["muted"],
                    gridColor=t["chart_grid"],
                    domainColor=t["border"],
                    labelPadding=6,
                ),
            ),
            color=alt.condition(
                alt.datum.is_promo_opportunity,
                alt.value(t["primary"]),
                alt.value(t["chart_neutral_bar"]),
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
        .mark_rule(color=t["violet"], strokeDash=[5, 4], strokeWidth=1.8)
        .encode(x="threshold:Q")
    )

    return (
        alt.layer(bars, threshold_rule)
        .properties(
            height=max(180, 48 * len(promos_df)),
            background="transparent",
            padding={"top": 8, "right": 12, "bottom": 8, "left": 8},
        )
        .configure_view(strokeWidth=0)
    )
