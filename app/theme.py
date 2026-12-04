"""Minimalist blue-purple (indigo-violet) visual styling for the Streamlit dashboard."""

from __future__ import annotations

import streamlit as st

PALETTE = {
    "primary": "#5B5CE6",
    "primary_dark": "#4338CA",
    "violet": "#7C3AED",
    "lavender_bg": "#EEF0FA",
    "surface": "#FFFFFF",
    "page_bg": "#F8F9FD",
    "border": "#E2E6F5",
    "text": "#1E1B4B",
    "muted": "#64748B",
    "success": "#10B981",
    "neutral_bar": "#C7D2FE",
}

MINIMAL_CSS = """
<style>
/* Clean layout spacing */
.block-container {
    padding-top: 2rem;
    padding-bottom: 2.5rem;
    max-width: 1220px;
}

/* Hide noisy default footer and header decoration */
footer { visibility: hidden; }
[data-testid="stDecoration"] {
    background: linear-gradient(90deg, #4338CA 0%, #5B5CE6 50%, #7C3AED 100%);
    height: 3px;
}

/* Typography refinement */
h1, h2, h3 {
    color: #1E1B4B;
    letter-spacing: -0.02em;
    font-weight: 600;
}
h1 {
    font-size: 1.75rem !important;
    margin-bottom: 0.25rem !important;
}
h2, h3 {
    font-size: 1.15rem !important;
    margin-top: 1.25rem !important;
}

/* Minimalist KPI metric cards */
[data-testid="stMetric"] {
    background-color: #FFFFFF;
    border: 1px solid #E2E6F5;
    border-radius: 12px;
    padding: 0.95rem 1.15rem;
    box-shadow: 0 1px 2px rgba(30, 27, 75, 0.04);
}
[data-testid="stMetricLabel"] {
    color: #64748B;
    font-size: 0.82rem;
    font-weight: 500;
}
[data-testid="stMetricValue"] {
    color: #1E1B4B;
    font-size: 1.55rem;
    font-weight: 600;
}

/* Sidebar styling */
section[data-testid="stSidebar"] {
    background-color: #EEF0FA;
    border-right: 1px solid #E2E6F5;
}
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] {
    gap: 0.35rem;
}
section[data-testid="stSidebar"] .stRadio label {
    padding: 0.45rem 0.7rem;
    border-radius: 8px;
    transition: background-color 0.15s ease;
}
section[data-testid="stSidebar"] .stRadio label:hover {
    background-color: rgba(91, 92, 230, 0.08);
}

/* Subtle cards & containers */
[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: #FFFFFF;
    border-color: #E2E6F5 !important;
    border-radius: 12px !important;
}

/* Buttons & link buttons */
.stButton > button, .stLinkButton > a {
    border-radius: 8px;
    font-weight: 500;
}
.stButton > button[kind="primary"] {
    background-color: #5B5CE6;
    border-color: #5B5CE6;
}
.stButton > button[kind="primary"]:hover {
    background-color: #4338CA;
    border-color: #4338CA;
}

/* Clean dividers */
hr {
    border-color: #E2E6F5 !important;
    margin: 1.4rem 0 !important;
}

/* Subtle sidebar brand mark */
.ps-brand {
    font-size: 1.15rem;
    font-weight: 700;
    color: #1E1B4B;
    letter-spacing: -0.02em;
    margin-bottom: 0.1rem;
}
.ps-brand-accent {
    color: #5B5CE6;
}
.ps-subtitle {
    font-size: 0.78rem;
    color: #64748B;
    margin-bottom: 1rem;
}
.ps-badge {
    display: inline-block;
    padding: 0.15rem 0.55rem;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 600;
    background-color: #EEF0FA;
    color: #4338CA;
    margin-bottom: 0.4rem;
}
</style>
"""


def apply_minimal_theme() -> None:
    """Inject clean blue-purple CSS styling once per page render."""
    st.markdown(MINIMAL_CSS, unsafe_allow_html=True)
