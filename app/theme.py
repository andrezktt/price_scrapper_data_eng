"""Unified Dark (default) and Light minimalist blue-purple themes for Streamlit."""

from __future__ import annotations

from typing import Literal

ThemeMode = Literal["dark", "light"]

THEMES: dict[ThemeMode, dict[str, str]] = {
    "dark": {
        "page_bg": "#0F1020",
        "sidebar_bg": "#15172B",
        "card_bg": "#191C33",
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
        "chart_point": "#A5B4FC",
        "chart_grad_top": "rgba(124, 127, 242, 0.28)",
        "chart_grad_bottom": "rgba(124, 127, 242, 0.02)",
        "chart_grid": "#232746",
        "chart_neutral_bar": "#3B3F6E",
        "shadow": "0 2px 8px rgba(0, 0, 0, 0.25)",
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
        "chart_grad_top": "rgba(91, 92, 230, 0.20)",
        "chart_grad_bottom": "rgba(91, 92, 230, 0.01)",
        "chart_grid": "#EEF0FA",
        "chart_neutral_bar": "#C7D2FE",
        "shadow": "0 1px 3px rgba(30, 27, 75, 0.05)",
        "color_scheme": "light",
    },
}


def get_theme_tokens(mode: str = "dark") -> dict[str, str]:
    """Return harmonized design tokens for 'dark' (default) or 'light' mode."""
    normalized: ThemeMode = "light" if str(mode).strip().lower() == "light" else "dark"
    return THEMES[normalized]


def build_theme_css(mode: str = "dark") -> str:
    """Generate unified CSS overriding all Streamlit surfaces so backgrounds never clash."""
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

.block-container {{
    padding-top: 2rem;
    padding-bottom: 2.5rem;
    max-width: 1220px;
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
    font-size: 1.75rem !important;
    margin-bottom: 0.2rem !important;
}}
h2, h3 {{
    font-size: 1.12rem !important;
    margin-top: 1.25rem !important;
}}
[data-testid="stCaptionContainer"] p,
.stCaption {{
    color: {t["muted"]} !important;
}}

/* Sidebar */
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] > div {{
    background-color: {t["sidebar_bg"]} !important;
    border-right: 1px solid {t["border"]};
}}
section[data-testid="stSidebar"] a {{
    color: {t["primary"]} !important;
    text-decoration: none;
}}
section[data-testid="stSidebar"] a:hover {{
    text-decoration: underline;
}}
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] {{
    gap: 0.3rem;
}}
section[data-testid="stSidebar"] .stRadio label {{
    padding: 0.45rem 0.75rem;
    border-radius: 8px;
    transition: background-color 0.15s ease;
}}
section[data-testid="stSidebar"] .stRadio label:hover {{
    background-color: {t["badge_bg"]};
}}

/* Unified KPI cards, bordered containers, forms, and expanders */
[data-testid="stMetric"] {{
    background-color: {t["card_bg"]} !important;
    border: 1px solid {t["border"]} !important;
    border-radius: 12px;
    padding: 0.95rem 1.15rem;
    box-shadow: {t["shadow"]};
}}
[data-testid="stMetricLabel"] p,
[data-testid="stMetricLabel"] {{
    color: {t["muted"]} !important;
    font-size: 0.82rem;
    font-weight: 500;
}}
[data-testid="stMetricValue"] {{
    color: {t["text"]} !important;
    font-size: 1.5rem;
    font-weight: 600;
}}

[data-testid="stVerticalBlockBorderWrapper"],
[data-testid="stForm"],
[data-testid="stExpander"] {{
    background-color: {t["card_bg"]} !important;
    border: 1px solid {t["border"]} !important;
    border-radius: 12px !important;
}}
[data-testid="stExpander"] summary {{
    color: {t["text"]} !important;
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
    margin: 1.35rem 0 !important;
}}

/* Brand & Badge */
.ps-brand {{
    font-size: 1.2rem;
    font-weight: 700;
    color: {t["text"]};
    letter-spacing: -0.02em;
    margin-bottom: 0.1rem;
}}
.ps-brand-accent {{
    color: {t["primary"]};
}}
.ps-subtitle {{
    font-size: 0.78rem;
    color: {t["muted"]};
    margin-bottom: 1rem;
}}
.ps-badge {{
    display: inline-block;
    padding: 0.16rem 0.6rem;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 600;
    background-color: {t["badge_bg"]};
    color: {t["badge_text"]};
    margin-bottom: 0.45rem;
}}
</style>
"""


def apply_minimal_theme(mode: str = "dark") -> None:
    """Inject harmonized Dark or Light blue-purple CSS into the active Streamlit page."""
    import streamlit as st

    st.markdown(build_theme_css(mode), unsafe_allow_html=True)
