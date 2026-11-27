import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

from utils.part3_analysis import align_weekly_weather_and_reservoir
from utils.part3_streamlit import load_weather_for_area, select_electricity_area
from utils.nve_data import load_reservoir_data
from utils.plot_theme import style_nmbu_figure


# This page provides the Streamlit equivalent of the notebook's sliding-window
# correlation and exposes both lag and window length as local controls.
st.title("Sliding-window correlation")
st.write("Compare selected weather properties with the reservoir filling series.")

# Shared electricity-area selection keeps this analysis linked to the
# Magasinstatistikk data used by the reservoir pages.
reservoir_data, area_number = select_electricity_area(
    "part4_correlation",
    default_area_number=3,
)
year = st.selectbox("Weather year", [2024], key="part4_correlation_year")
weather_property = st.selectbox(
    "Weather property",
    ["Precipitation", "Temperature"],
)

window_length = st.slider("Window length (weeks)", 12, 104, 52)
lag = st.slider("Lag (weeks)", 0, 52, 4)

try:
    weather = load_weather_for_area(area_number, year)
    reservoir = reservoir_data[
        reservoir_data["omrnr"] == area_number
    ].sort_values("dato_Id").set_index("dato_Id")["fyllingsgrad"]
    aligned = align_weekly_weather_and_reservoir(
        weather,
        reservoir,
        property_column=(
            "precipitation"
            if weather_property == "Precipitation"
            else "temperature_2m"
        ),
        lag_weeks=lag,
    )
except (requests.RequestException, RuntimeError, ValueError) as error:
    st.error(f"Could not load weather data: {error}")
else:
    if len(aligned) < window_length:
        st.info(
            f"Only {len(aligned)} aligned weekly observations are available; "
            f"the selected {window_length}-week window needs more data."
        )
    else:
        correlations = aligned["weather"].rolling(
            window_length,
            min_periods=window_length,
        ).corr(aligned["reservoir"])

        figure = go.Figure()
        figure.add_trace(go.Scatter(
            x=correlations.index,
            y=correlations,
            mode="lines",
            name=f"{weather_property} vs reservoir",
            line={"color": "#025C4F"},
        ))
        figure.update_layout(
            title=f"{window_length}-week sliding correlation",
            xaxis_title="Date",
            yaxis_title="Correlation",
            yaxis={"range": [-1, 1]},
        )
        style_nmbu_figure(figure, height=500)
        st.plotly_chart(figure, width="stretch")
        valid_correlations = correlations.dropna()
        if not valid_correlations.empty:
            strongest_date = valid_correlations.abs().idxmax()
            strongest = valid_correlations.loc[strongest_date]
            st.caption(
                f"Strongest absolute correlation in the loaded series: "
                f"{strongest:.3f} on {strongest_date:%Y-%m-%d}. "
                "Changes near ±1 indicate a stronger linear relationship."
            )
