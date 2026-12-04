"""Alert History audit log view backed by PostgreSQL `alert_history`."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.analytics_repository import (
    AnalyticsRepository,
    compute_alert_status_counts,
    format_brl,
    format_pct,
)

STATUS_BADGES = {
    "sent": "✅ Enviado",
    "dry_run": "🧪 Dry-Run",
    "failed": "❌ Falhou",
}

REASON_LABELS = {
    "both": "Alvo + ≥15% abaixo média 30d",
    "below_target": "Abaixo do preço-alvo",
    "below_30d_avg_15pct": "≥15% abaixo média 30d",
}


def render_alerts_log(analytics_repo: AnalyticsRepository) -> None:
    st.title("🔔 Histórico de Alertas (Telegram)")
    st.caption(
        "Auditoria completa dos disparos registrados na tabela `alert_history` (controle de idempotência de 24h)."
    )

    all_recent = analytics_repo.list_alert_history(limit=500)
    counts = compute_alert_status_counts(all_recent)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Registrado", counts["total"])
    k2.metric("Enviados (Telegram)", counts["sent"])
    k3.metric("Dry-Run (Simulação)", counts["dry_run"])
    k4.metric("Falhas", counts["failed"])

    st.divider()

    f1, f2, f3 = st.columns([1, 1, 1])
    status_filter = f1.selectbox("Status", options=["Todos", "sent", "dry_run", "failed"], index=0, key="al_status")
    source_filter = f2.selectbox("Loja", options=["Todas", "amazon", "aliexpress"], index=0, key="al_src")
    limit = f3.selectbox("Limite de registros", options=[25, 50, 100, 250], index=2, key="al_limit")

    rows = analytics_repo.list_alert_history(
        status=None if status_filter == "Todos" else status_filter,
        source=None if source_filter == "Todas" else source_filter,
        limit=limit,
    )

    if not rows:
        st.info(
            "Nenhum alerta registrado para os filtros selecionados. "
            "Alertas são gravados quando um produto atinge `preco_atual <= preco_alvo` "
            "ou `preco_atual <= media_30d * 0.85`."
        )
        return

    table_df = pd.DataFrame(
        [
            {
                "ID": r.id,
                "Data / Hora": r.sent_at.strftime("%d/%m/%Y %H:%M:%S"),
                "Status": STATUS_BADGES.get(r.status, r.status),
                "Produto": r.product_name,
                "Loja": r.source.capitalize(),
                "Preço Alertado": format_brl(r.alerted_price),
                "Preço-Alvo": format_brl(r.target_price),
                "Média 30d": format_brl(r.avg_price_30d),
                "Desc. 30d": format_pct(r.discount_vs_avg_30d_pct),
                "Motivo": REASON_LABELS.get(r.trigger_reason, r.trigger_reason),
                "Msg ID": r.telegram_message_id or "-",
                "Erro": r.error_message or "-",
            }
            for r in rows
        ]
    )
    st.dataframe(table_df, use_container_width=True, hide_index=True)

    st.subheader("💬 Pré-visualização de Mensagem")
    msg_options = {
        f"#{r.id} — {r.product_name} ({format_brl(r.alerted_price)}) [{r.status}]": r
        for r in rows[:30]
    }
    selected_key = st.selectbox("Selecione um alerta para inspecionar a mensagem", options=list(msg_options.keys()))
    selected_row = msg_options[selected_key]
    with st.container(border=True):
        st.markdown(selected_row.message_text, unsafe_allow_html=True)
        if selected_row.error_message:
            st.error(f"Erro registrado: {selected_row.error_message}")
