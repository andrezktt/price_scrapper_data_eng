"""Minimalist Multipage Analytical Dashboard with One-Click Ephemeral Pipeline Trigger."""

from __future__ import annotations

import streamlit as st

from app.analytics_repository import AnalyticsRepository
from app.db import run_migrations
from app.pipeline_runner import PipelineRunner, PipelineSnapshot
from app.theme import apply_minimal_theme
from app.views.alerts_log import render_alerts_log
from app.views.overview import render_overview
from app.views.price_history import render_price_history
from app.views.wishlist_manager import render_wishlist_manager
from app.wishlist_repository import WishlistRepository


@st.cache_resource
def _bootstrap_database() -> list[str]:
    """Run idempotent SQL migrations (001-003) once per Streamlit server process."""
    return run_migrations()


@st.cache_resource
def _get_pipeline_runner() -> PipelineRunner:
    """Singleton pipeline runner shared across sessions to prevent concurrent runs."""
    return PipelineRunner()


PAGES = (
    "Visão Geral",
    "Histórico de Preços",
    "Wishlist",
    "Alertas",
)


def _render_snapshot_details(snap: PipelineSnapshot) -> None:
    if snap.status == "running":
        elapsed = f" · {snap.duration_seconds}s" if snap.duration_seconds is not None else ""
        st.progress(snap.progress, text=f"Etapa {snap.step_index}/{snap.total_steps}{elapsed}")
        st.caption(snap.step_label)
    elif snap.status == "success":
        dur = f" em {snap.duration_seconds}s" if snap.duration_seconds is not None else ""
        st.success(f"Concluído{dur}.")
        if snap.alert_summary is not None:
            sent = snap.alert_summary.get("sent", 0)
            dry = snap.alert_summary.get("dry_run", 0)
            supp = snap.alert_summary.get("suppressed", 0)
            st.caption(f"Alertas: {sent} enviado(s) · {dry} dry-run · {supp} suprimido(s)")
    elif snap.status == "error":
        st.error(snap.error_message or "Falha ao executar o pipeline.")

    if snap.logs:
        with st.expander("Logs da execução", expanded=(snap.status == "error")):
            st.code("\n".join(snap.logs[-25:]), language="text")


@st.fragment(run_every="3s")
def _render_live_pipeline_progress(runner: PipelineRunner) -> None:
    """Poll pipeline progress every 3s while active and refresh full dashboard on completion."""
    snap = runner.get_snapshot()
    _render_snapshot_details(snap)
    if not snap.is_running and snap.run_id > 0:
        last_seen = st.session_state.get("last_completed_pipeline_run_id", 0)
        if snap.run_id != last_seen:
            st.session_state["last_completed_pipeline_run_id"] = snap.run_id
            st.rerun(scope="app")


def main() -> None:
    st.set_page_config(
        page_title="Price Scrapper",
        page_icon="◈",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    if "ui_theme" not in st.session_state:
        st.session_state["ui_theme"] = "dark"

    theme_mode: str = st.session_state["ui_theme"]
    apply_minimal_theme(theme_mode)

    try:
        _bootstrap_database()
    except Exception as exc:
        st.error(f"Erro ao conectar/migrar o PostgreSQL (`price_monitor`): {exc}")
        st.stop()

    runner = _get_pipeline_runner()
    snap = runner.get_snapshot()

    with st.sidebar:
        st.markdown(
            '<div class="ps-brand">Price<span class="ps-brand-accent">Scrapper</span></div>'
            '<div class="ps-subtitle">Monitoramento de Preços</div>',
            unsafe_allow_html=True,
        )

        selected_page = st.radio(
            "Navegação",
            options=list(PAGES),
            index=0,
            label_visibility="collapsed",
        )

        st.divider()

        run_clicked = st.button(
            "Executando pipeline..." if snap.is_running else "Atualizar dados",
            type="primary",
            disabled=snap.is_running,
            use_container_width=True,
            help="Liga os motores efêmeros, coleta os preços, executa Bronze → Silver → Gold, envia alertas no Telegram e libera a RAM automaticamente.",
        )
        if run_clicked:
            started = runner.start_background()
            if started:
                st.rerun()

        if snap.is_running:
            _render_live_pipeline_progress(runner)
        elif snap.status in ("success", "error"):
            st.session_state["last_completed_pipeline_run_id"] = snap.run_id
            _render_snapshot_details(snap)

        if st.button("Recarregar tela", use_container_width=True):
            st.rerun()

        toggle_label = "Alternar para modo claro" if theme_mode == "dark" else "Alternar para modo escuro"
        if st.button(toggle_label, use_container_width=True):
            st.session_state["ui_theme"] = "light" if theme_mode == "dark" else "dark"
            st.rerun()

        st.divider()
        st.caption("Serviços locais")
        st.markdown(
            "[Airflow](http://localhost:8088) · "
            "[Spark](http://localhost:8080) · "
            "[SeaweedFS](http://localhost:8888/buckets/)"
        )

    analytics_repo = AnalyticsRepository()
    wishlist_repo = WishlistRepository()

    if selected_page == PAGES[0]:
        render_overview(analytics_repo, theme_mode=theme_mode)
    elif selected_page == PAGES[1]:
        render_price_history(analytics_repo, theme_mode=theme_mode)
    elif selected_page == PAGES[2]:
        render_wishlist_manager(wishlist_repo)
    elif selected_page == PAGES[3]:
        render_alerts_log(analytics_repo)


if __name__ == "__main__":
    main()
