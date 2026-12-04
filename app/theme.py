"""Unified Dark (default) and Light minimalist blue-purple themes for Streamlit."""

from __future__ import annotations

from typing import Literal

ThemeMode = Literal["dark", "light"]

THEMES: dict[ThemeMode, dict[str, str]] = {
    "dark": {
        "page_bg": "#0F1020",
        "sidebar_bg": "#15172B",
        "card_bg": "#181B32",
        "input_bg": "#1E223D",
        "border": "#2A2E52",
        "text": "#ECEDFA",
        "muted": "#9BA1C4",
        "primary": "#7C7FF2",
        "primary_hover": "#6366F1",
        "violet": "#A78BFA",
        "badge_bg": "#252950",
        "badge_text": "#C4B5FD",
        "success": "#34D399",
        "chart_line": "#7C7FF2",
        "chart_point": "#C4B5FD",
        "chart_grid": "#232746",
        "chart_neutral_bar": "#3B3F6E",
        "shadow": "0 2px 10px rgba(0, 0, 0, 0.22)",
        "color_scheme": "dark",
    },
    "light": {
        "page_bg": "#FFFFFF",
        "sidebar_bg": "#F5F6FC",
        "card_bg": "#F8F9FE",
        "input_bg": "#FFFFFF",
        "border": "#E3E6F5",
        "text": "#1E1B4B",
        "muted": "#64748B",
        "primary": "#5B5CE6",
        "primary_hover": "#4338CA",
        "violet": "#7C3AED",
        "badge_bg": "#EAEBFF",
        "badge_text": "#4338CA",
        "success": "#10B981",
        "chart_line": "#5B5CE6",
        "chart_point": "#4338CA",
        "chart_grid": "#EEF0FA",
        "chart_neutral_bar": "#C7D2FE",
        "shadow": "0 1px 4px rgba(30, 27, 75, 0.05)",
        "color_scheme": "light",
    },
}


def get_theme_tokens(mode: str = "dark") -> dict[str, str]:
    """Return harmonized design tokens for 'dark' (default) or 'light' mode."""
    normalized: ThemeMode = "light" if str(mode).strip().lower() == "light" else "dark"
    return THEMES[normalized]


def build_theme_css(mode: str = "dark") -> str:
    """Generate clean, spacious CSS without accidentally boxing Streamlit layout wrappers."""
    t = get_theme_tokens(mode)
    return f"""
<style>
:root {{
    color-scheme: {t["color_scheme"]};
}}

/* Uniform page, main view, and top header background */
html, body, .stApp,
[data-testid="stAppViewContainer"],
[data-testid="stMain"],
header[data-testid="stHeader"] {{
    background-color: {t["page_bg"]} !important;
    color: {t["text"]} !important;
}}

/* Generous, balanced container spacing */
.block-container {{
    padding: 2.5rem 3rem 3.5rem 3rem !important;
    max-width: 1240px !important;
}}

footer {{ visibility: hidden; }}
[data-testid="stDecoration"] {{
    background: linear-gradient(90deg, {t["primary_hover"]} 0%, {t["primary"]} 55%, {t["violet"]} 100%);
    height: 3px;
}}

/* Typography */
h1, h2, h3, h4, p, li, label, span,
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li {{
    color: {t["text"]};
}}
h1, h2, h3 {{
    letter-spacing: -0.02em;
    font-weight: 600;
}}
h1 {{
    font-size: 1.85rem !important;
    margin-bottom: 0.3rem !important;
}}
h2, h3 {{
    font-size: 1.15rem !important;
    margin-top: 1.5rem !important;
    margin-bottom: 0.75rem !important;
}}
[data-testid="stCaptionContainer"] p,
.stCaption {{
    color: {t["muted"]} !important;
    font-size: 0.88rem !important;
}}

/* Sidebar — clean surface with generous inner padding, no inner wrapper borders */
section[data-testid="stSidebar"] {{
    background-color: {t["sidebar_bg"]} !important;
    border-right: 1px solid {t["border"]} !important;
}}
section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {{
    padding: 1.75rem 1.25rem !important;
}}
section[data-testid="stSidebar"] a {{
    color: {t["primary"]} !important;
    text-decoration: none;
}}
section[data-testid="stSidebar"] a:hover {{
    text-decoration: underline;
}}
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] {{
    gap: 0.35rem;
}}
section[data-testid="stSidebar"] .stRadio label {{
    padding: 0.5rem 0.75rem;
    border-radius: 8px;
    transition: background-color 0.15s ease;
}}
section[data-testid="stSidebar"] .stRadio label:hover {{
    background-color: {t["badge_bg"]};
}}

/* KPI metric cards */
[data-testid="stMetric"] {{
    background-color: {t["card_bg"]} !important;
    border: 1px solid {t["border"]} !important;
    border-radius: 12px;
    padding: 1.1rem 1.25rem !important;
    box-shadow: {t["shadow"]};
}}
[data-testid="stMetricLabel"] p,
[data-testid="stMetricLabel"] {{
    color: {t["muted"]} !important;
    font-size: 0.82rem !important;
    font-weight: 500 !important;
    margin-bottom: 0.25rem !important;
}}
[data-testid="stMetricValue"] {{
    color: {t["text"]} !important;
    font-size: 1.55rem !important;
    font-weight: 600 !important;
}}

/* Forms & Expanders — cleanly padded */
[data-testid="stForm"] {{
    background-color: {t["card_bg"]} !important;
    border: 1px solid {t["border"]} !important;
    border-radius: 12px !important;
    padding: 1.4rem 1.5rem !important;
}}
[data-testid="stExpander"] {{
    background-color: {t["card_bg"]} !important;
    border: 1px solid {t["border"]} !important;
    border-radius: 12px !important;
    overflow: hidden;
}}
[data-testid="stExpander"] details summary {{
    padding: 0.85rem 1.15rem !important;
    color: {t["text"]} !important;
    font-weight: 500;
}}
[data-testid="stExpander"] [data-testid="stExpanderDetails"] {{
    padding: 0.25rem 1.15rem 1.15rem 1.15rem !important;
}}

/* Inputs & Selects */
[data-baseweb="input"] > div,
[data-baseweb="base-input"],
[data-baseweb="select"] > div {{
    background-color: {t["input_bg"]} !important;
    border-color: {t["border"]} !important;
    color: {t["text"]} !important;
    border-radius: 8px !important;
}}
[data-baseweb="input"] input,
[data-baseweb="select"] span,
[data-baseweb="select"] input {{
    color: {t["text"]} !important;
}}

/* Buttons & Link Buttons */
.stButton > button,
.stLinkButton > a {{
    border-radius: 8px !important;
    font-weight: 500 !important;
    padding: 0.5rem 1rem !important;
    border: 1px solid {t["border"]} !important;
    background-color: {t["card_bg"]} !important;
    color: {t["text"]} !important;
}}
.stButton > button:hover,
.stLinkButton > a:hover {{
    border-color: {t["primary"]} !important;
    color: {t["primary"]} !important;
}}
.stButton > button[kind="primary"] {{
    background-color: {t["primary"]} !important;
    border-color: {t["primary"]} !important;
    color: #FFFFFF !important;
}}
.stButton > button[kind="primary"]:hover {{
    background-color: {t["primary_hover"]} !important;
    border-color: {t["primary_hover"]} !important;
    color: #FFFFFF !important;
}}

/* Dataframes & Alerts */
[data-testid="stDataFrame"] {{
    border: 1px solid {t["border"]};
    border-radius: 10px;
    overflow: hidden;
}}
[data-testid="stAlert"] {{
    background-color: {t["card_bg"]} !important;
    border: 1px solid {t["border"]} !important;
    border-radius: 10px !important;
    color: {t["text"]} !important;
}}

hr {{
    border-color: {t["border"]} !important;
    margin: 1.65rem 0 !important;
}}

/* Brand & Promo Highlight Cards */
.ps-brand {{
    font-size: 1.25rem;
    font-weight: 700;
    color: {t["text"]};
    letter-spacing: -0.02em;
    margin-bottom: 0.15rem;
}}
.ps-brand-accent {{
    color: {t["primary"]};
}}
.ps-subtitle {{
    font-size: 0.8rem;
    color: {t["muted"]};
    margin-bottom: 1.25rem;
}}
.ps-deal-card {{
    background-color: {t["card_bg"]};
    border: 1px solid {t["border"]};
    border-radius: 12px;
    padding: 1.25rem 1.35rem;
    box-shadow: {t["shadow"]};
    margin-bottom: 0.75rem;
}}
.ps-badge {{
    display: inline-block;
    padding: 0.2rem 0.65rem;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 600;
    background-color: {t["badge_bg"]};
    color: {t["badge_text"]};
    margin-bottom: 0.65rem;
}}
.ps-deal-title {{
    font-size: 1.02rem;
    font-weight: 600;
    color: {t["text"]};
    margin-bottom: 0.75rem;
}}
.ps-deal-price {{
    font-size: 1.65rem;
    font-weight: 700;
    color: {t["text"]};
    line-height: 1.2;
}}
.ps-deal-delta {{
    font-size: 0.84rem;
    font-weight: 500;
    color: {t["success"]};
    margin-top: 0.2rem;
    margin-bottom: 0.8rem;
}}
.ps-deal-meta {{
    font-size: 0.82rem;
    color: {t["muted"]};
    margin-bottom: 1rem;
}}
.ps-deal-link {{
    display: block;
    text-align: center;
    padding: 0.55rem 0.9rem;
    border-radius: 8px;
    border: 1px solid {t["border"]};
    background-color: {t["input_bg"]};
    color: {t["text"]} !important;
    text-decoration: none !important;
    font-size: 0.88rem;
    font-weight: 500;
    transition: border-color 0.15s ease, color 0.15s ease;
}}
.ps-deal-link:hover {{
    border-color: {t["primary"]};
    color: {t["primary"]} !important;
}}
</style>
"""


def apply_minimal_theme(mode: str = "dark") -> None:
    """Inject harmonized Dark or Light blue-purple CSS into the active Streamlit page."""
    import streamlit as st

    st.markdown(build_theme_css(mode), unsafe_allow_html=True)
