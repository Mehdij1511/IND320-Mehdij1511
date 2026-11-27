import streamlit as st
import requests

from utils.mongo_data import era5_mongodb_cache_configured
from utils.part3_analysis import (
    plot_weather_anomalies_plotly,
    plot_weather_satv_plotly,
)
from utils.part3_streamlit import load_weather_for_area, select_electricity_area
from utils.part3_data import Era5ApiBudgetExceeded
from utils.plot_theme import style_nmbu_figure


st.title("Open-Meteo weather outliers")
st.write(
    "Download hourly ERA5 precipitation and temperature for the selected "
    "Magasinstatistikk electricity area."
)

_, area_number = select_electricity_area(
    "part3_weather_cached_default",
    default_area_number=3,
)
year = st.selectbox("Weather data year", options=[2024], key="part3_weather_year")
st.caption(
    "NO3 is selected by default because its complete 2024 weather series is "
    "cached locally. Loading other areas may require additional API requests."
)
st.caption(
    "New requests use conservative rolling budgets of 4,500 calls per hour and "
    "9,500 calls per 24 hours, below Open-Meteo's published limits. "
    "Completed batches and full area/year results are cached locally and shared "
    "across app instances through MongoDB when configured. "
    "Rate-limited requests are not retried automatically."
)
if not era5_mongodb_cache_configured():
    st.info(
        "MONGODB_URI is not configured, so the shared cache and request budget "
        "are local to this app instance."
    )

# Only contact the weather API after the user asks to load the data.
if st.button(
    f"Download or load NO{area_number} weather data",
    key="part3_weather_download",
):
    try:
        with st.spinner(
            "Checking the cache first and downloading anything that's missing. "
            "This can take a few minutes; completed batches are reused.",
            show_time=True,
        ):
            weather_data = load_weather_for_area(area_number, year)
    except Era5ApiBudgetExceeded as error:
        st.warning(str(error))
    except requests.HTTPError as error:
        response = error.response
        status = response.status_code if response is not None else "unknown"
        st.error(f"Open-Meteo rejected the request (HTTP {status}). {error}")
    except requests.Timeout:
        st.warning(
            "Open-Meteo did not respond within the time limit. The completed "
            "batches remain cached; please retry later."
        )
    except (RuntimeError, ValueError) as error:
        st.error(f"Could not prepare the weather data: {error}")
    else:
        st.session_state["part3_weather_data"] = weather_data
        st.session_state["part3_weather_selection"] = (area_number, year)

weather_selection = st.session_state.get("part3_weather_selection")
weather_data = st.session_state.get("part3_weather_data")
if weather_selection != (area_number, year):
    weather_data = None

weather_property = st.segmented_control(
    "Weather property",
    ["Temperature", "Precipitation"],
    default="Temperature",
) or "Temperature"

analysis_method = st.selectbox(
    "Outlier analysis method",
    ["SATV / SPC", "Local Outlier Factor"],
    key="part3_outlier_method",
)

property_config = {
    "Temperature": {
        "value_column": "temperature_2m",
        "unit": "deg C",
        "clamp_lower_zero": False,
        "count_label": "Temperature outliers",
    },
    "Precipitation": {
        "value_column": "precipitation",
        "unit": "mm",
        "clamp_lower_zero": True,
        "count_label": "Precipitation outliers",
    },
}[weather_property]

st.subheader(
    f"{weather_property} outliers (SATV / SPC)"
    if analysis_method == "SATV / SPC"
    else f"{weather_property} anomalies (Local Outlier Factor)"
)

if analysis_method == "SATV / SPC":
    frequency_cutoff = st.slider(
        "DCT frequency cut-off",
        min_value=1,
        max_value=1000,
        value=52,
        key="part3_spc_cutoff",
    )
    standard_deviations = st.slider(
        "Number of robust standard deviations",
        min_value=1.0,
        max_value=6.0,
        value=3.0,
        step=0.25,
        key="part3_spc_std",
    )
else:
    contamination = st.slider(
        "Expected anomaly proportion",
        min_value=0.001,
        max_value=0.10,
        value=0.01,
        step=0.001,
        format="%.3f",
        key="part3_lof_contamination",
    )

if weather_data is None:
    st.info("Download the selected area's weather data to view this analysis.")
else:
    try:
        if analysis_method == "SATV / SPC":
            figure, summary, outliers = plot_weather_satv_plotly(
                weather_data,
                value_column=property_config["value_column"],
                property_name=weather_property,
                unit=property_config["unit"],
                frequency_cutoff=frequency_cutoff,
                n_standard_deviations=standard_deviations,
                clamp_lower_zero=property_config["clamp_lower_zero"],
            )
            count_value = summary["outliers"]
            pct_value = summary["outlier_percentage"]
        else:
            figure, summary, outliers = plot_weather_anomalies_plotly(
                weather_data,
                value_column=property_config["value_column"],
                property_name=weather_property,
                unit=property_config["unit"],
                contamination=contamination,
            )
            count_value = summary["anomalies"]
            pct_value = summary["anomaly_percentage"]
    except (TypeError, ValueError) as error:
        st.error(f"Could not analyse {weather_property.lower()} data: {error}")
    else:
        style_nmbu_figure(figure, height=500)
        st.plotly_chart(figure, width="stretch")
        st.metric(
            property_config["count_label"],
            count_value,
            f"{pct_value:.2f}% of observations",
        )
        st.dataframe(outliers, hide_index=True, width="stretch")
