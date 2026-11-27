# Import libraries
from pathlib import Path
import runpy

import streamlit as st

# Determine root path of the project
PROJECT_ROOT = Path(__file__).parent

# Configure the Streamlit app
st.set_page_config(
    page_title="IND320 Portfolio APP",
    page_icon=":chart_with_upwards_trend:",
    layout="wide",
)

# Apply custom CSS styles to the app
st.markdown(
    """
    <style>
    .main-text { color: #000000; font-size: 1.5rem; }
    .stApp { background: #DBF8F4; color: #000000; }
    .block-container { padding: 3.75rem 2rem 3rem 2rem; }
    .stApp h1 { color: #025C4F; font-size: 2.75rem; }
    .app-brand {
        color: #025C4F;
        font-size: 1.75rem;
        line-height: 1.1;
        font-weight: 700;
        margin-top: 0.65rem;
        white-space: nowrap;
    }
    [data-testid="stColumn"] [data-testid="stVerticalBlockBorderWrapper"] {
        background: #FFFFFF;
    }
    [data-testid="stSidebar"] { background: #008571; }
    [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] p,
    [data-testid="stSidebar"] label { color: #FFFFFF; }
    [data-testid="stSidebar"] .stButton > button {
        background: transparent;
        border: none;
        box-shadow: none;
        color: #FFFFFF;
        justify-content: flex-start;
        padding: 0.15rem 0 0.15rem 1.25rem;
        min-height: 0;
        text-align: left;
    }
    [data-testid="stSidebar"] .stButton > button:hover,
    [data-testid="stSidebar"] .stButton > button:focus,
    [data-testid="stSidebar"] .stButton > button:active {
        background: transparent;
        border: none;
        box-shadow: none;
        color: #FFFFFF;
    }
    [data-testid="stSidebar"] .stButton > button[kind="primary"] {
        background: #DBF8F4;
        color: #025C4F;
        font-weight: 700;
        border-radius: 0.35rem;
    }
    [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover,
    [data-testid="stSidebar"] .stButton > button[kind="primary"]:focus,
    [data-testid="stSidebar"] .stButton > button[kind="primary"]:active {
        background: #DBF8F4;
        color: #025C4F;
    }
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] {
        background: #DBF8F4;
        color: #025C4F;
        font-weight: 700;
        border-radius: 0.35rem;
    }
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"]:hover,
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"]:focus,
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"]:active {
        background: #DBF8F4;
        color: #025C4F;
    }
    [data-testid="stSidebar"] .stButton > button[kind="primary"] p,
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] p {
        color: #025C4F;
        font-weight: 700;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Add a logo and title to the app
logo, title = st.columns([1, 5])
logo.image(PROJECT_ROOT / "NMBU_Logo.png", width=120)
title.markdown(
    '<div class="app-brand">IND320 Portfolio APP</div>',
    unsafe_allow_html=True,
)
st.space("small")

# Organize the application by analysis topic.
pages = {
    "Overview": {
        "Overview": "app_pages/overview.py",
    },
    "Reservoirs": {
        "Reservoir snapshot": "app_pages/reservoir_snapshot.py",
        "Reservoir table": "app_pages/reservoir_table.py",
        "Reservoir plot": "app_pages/reservoir_plot.py",
        "Reservoir seasonality": "app_pages/reservoir_seasonality.py",
        "Area map": "app_pages/map.py",
        "Reservoir forecast": "app_pages/forecast.py",
    },
    "Weather": {
        "Weather outliers": "app_pages/weather_outliers.py",
        "Sliding-window correlation": "app_pages/correlation.py",
    },
    "Electricity flows": {
        "Live physical flows": "app_pages/entsoe_api.py",
        "Monthly processed flows": "app_pages/mongodb.py",
    },
    "Currency": {
        "Currency rates": "app_pages/currency.py",
    },
    "Data sources": {
        "Sources and data lineage": "app_pages/data_sources.py",
    },
}

# Add a simple hierarchical sidebar navigation.
st.sidebar.title("Navigation")

if "selected_page" not in st.session_state:
    st.session_state["selected_page"] = "Overview"

for source, source_pages in pages.items():
    if source == "Overview":
        page_name = "Overview"
        if st.sidebar.button(
            page_name,
            key="nav_overview",
            type="primary" if st.session_state["selected_page"] == page_name else "secondary",
            width="stretch",
        ):
            st.session_state["selected_page"] = page_name
            st.rerun()
        continue

    st.sidebar.markdown(f"**{source}**")
    for page_name in source_pages:
        if st.sidebar.button(
            page_name,
            key=f"nav_{source}_{page_name}",
            type="primary" if st.session_state["selected_page"] == page_name else "secondary",
            width="stretch",
        ):
            st.session_state["selected_page"] = page_name
            st.rerun()

selected_page = st.session_state["selected_page"]

selected_source = next(
    source
    for source, source_pages in pages.items()
    if selected_page in source_pages
)

# Run the selected page if it exists, otherwise display an info message.
page_path = PROJECT_ROOT / pages[selected_source][selected_page]
if page_path.exists():
    runpy.run_path(str(page_path), run_name="__main__")
else:
    st.info(f"Create the page file here: {page_path.relative_to(PROJECT_ROOT)}")
