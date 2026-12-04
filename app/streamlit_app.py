"""Etapa 6 — Minimalist Multipage Analytical Dashboard with Dark (default) & Light Mode."""

from __future__ import annotations

import streamlit as st

from app.analytics_repository import AnalyticsRepository
from app.db import run_migrations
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


PAGES = (
    "Visão Geral",
    "Histórico de Preços",
    "Wishlist",
    "Alertas",
)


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

        toggle_label = "Alternar para modo claro" if theme_mode == "dark" else "Alternar para modo escuro"
        if st.button(toggle_label, use_container_width=True):
            st.session_state["ui_theme"] = "light" if theme_mode == "dark" else "dark"
            st.rerun()

        if st.button("Atualizar dados", use_container_width=True):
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
