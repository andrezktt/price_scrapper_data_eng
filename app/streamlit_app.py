"""Etapa 6 — Multipage Analytical Dashboard & Wishlist Manager (Streamlit + PostgreSQL)."""

from __future__ import annotations

import streamlit as st

from app.analytics_repository import AnalyticsRepository
from app.db import run_migrations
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
    "📊 Visão Geral & Oportunidades",
    "📈 Histórico de Preços",
    "🛒 Gestão da Wishlist",
    "🔔 Histórico de Alertas",
)


def main() -> None:
    st.set_page_config(
        page_title="Price Scrapper — Analytics & Wishlist",
        page_icon="📊",
        layout="wide",
    )

    try:
        _bootstrap_database()
    except Exception as exc:
        st.error(f"Erro ao conectar/migrar o PostgreSQL (`price_monitor`): {exc}")
        st.stop()

    with st.sidebar:
        st.title("🛒 Price Scrapper")
        st.caption("Data Engineering • Medallion Lakehouse")

        selected_page = st.radio(
            "Navegação",
            options=list(PAGES),
            index=0,
            label_visibility="collapsed",
        )

        st.divider()
        if st.button("🔄 Atualizar dados", use_container_width=True):
            st.rerun()

        st.divider()
        st.caption("**Interfaces da Stack Local**")
        st.markdown(
            "- [Airflow UI (`:8088`)](http://localhost:8088)\n"
            "- [Spark Master UI (`:8080`)](http://localhost:8080)\n"
            "- [SeaweedFS Filer (`:8888`)](http://localhost:8888/buckets/)"
        )

    analytics_repo = AnalyticsRepository()
    wishlist_repo = WishlistRepository()

    if selected_page == PAGES[0]:
        render_overview(analytics_repo)
    elif selected_page == PAGES[1]:
        render_price_history(analytics_repo)
    elif selected_page == PAGES[2]:
        render_wishlist_manager(wishlist_repo)
    elif selected_page == PAGES[3]:
        render_alerts_log(analytics_repo)


if __name__ == "__main__":
    main()
