from datetime import date

import pandas as pd
import requests
import streamlit as st

from utils.mongo_data import load_era5_weather_cache, save_era5_weather_cache
from utils.nve_data import load_reservoir_data
from utils.part3_data import REGION_CODES, download_era5_data

MAP_WEATHER_SAMPLES_PER_REGION = 5


def load_reservoir_data_for_app() -> pd.DataFrame:
    """Load NVE data with a clear Streamlit message when the API is unavailable."""
    try:
        return load_reservoir_data()
    except (requests.RequestException, RuntimeError, ValueError) as error:
        st.error(f"Could not load Magasinstatistikk data: {error}")
        st.stop()


def select_electricity_area(
    key_prefix: str,
    default_area_number: int | None = None,
) -> tuple[pd.DataFrame, int]:
    data = load_reservoir_data_for_app()
    electricity_data = data.loc[data["omrType"] == "EL"]
    area_numbers = sorted(electricity_data["omrnr"].dropna().unique())
    if not area_numbers:
        raise ValueError("Magasinstatistikk contains no electricity areas.")

    selected_price_area = st.session_state.get("selected_price_area")
    price_area_defaults = {
        "NO1": 1,
        "NO2": 2,
        "NO3": 3,
        "NO4": 4,
        "NO5": 5,
    }
    mapped_price_area = price_area_defaults.get(selected_price_area)
    price_area_state_key = f"{key_prefix}_selected_map_price_area"
    selected_region = st.session_state.get("selected_nve_region")
    region_defaults = {
        "R\u00d8": 1,
        "RS": 1,
        "RM": 3,
        "RN": 4,
        "RV": 5,
    }
    mapped_area = region_defaults.get(selected_region)
    region_state_key = f"{key_prefix}_selected_map_region"
    area_widget_key = f"{key_prefix}_area"
    if (
        mapped_price_area in area_numbers
        and st.session_state.get(price_area_state_key) != selected_price_area
    ):
        default_area_number = mapped_price_area
        if area_widget_key in st.session_state:
            st.session_state[area_widget_key] = mapped_price_area
        st.session_state[price_area_state_key] = selected_price_area
        st.session_state.pop(region_state_key, None)
    elif (
        mapped_area is not None
        and st.session_state.get(region_state_key) != selected_region
    ):
        default_area_number = mapped_area
        if area_widget_key in st.session_state:
            st.session_state[area_widget_key] = mapped_area
        st.session_state[region_state_key] = selected_region
        st.session_state.pop(price_area_state_key, None)

    default_index = (
        area_numbers.index(default_area_number)
        if default_area_number in area_numbers
        else 0
    )
    area_number = st.selectbox(
        "Electricity area",
        options=area_numbers,
        index=default_index,
        format_func=lambda value: f"NO{int(value)}",
        key=area_widget_key,
    )
    return electricity_data, int(area_number)


def reservoir_filling_series(
    electricity_data: pd.DataFrame,
    area_number: int,
) -> pd.Series:
    area_data = electricity_data.loc[
        electricity_data["omrnr"] == area_number
    ].sort_values("dato_Id")
    if area_data.empty:
        raise ValueError(f"Magasinstatistikk contains no data for NO{area_number}.")

    return area_data.set_index("dato_Id")["fyllingsgrad"]


@st.cache_data(
    ttl="1d",
    max_entries=5,
    show_spinner="Downloading ERA5 data from Open-Meteo...",
)
def load_weather_for_area(area_number: int, year: int) -> pd.DataFrame:
    samples_per_region = 1000
    random_seed = 42
    shared_cache = load_era5_weather_cache(
        area_number,
        year,
        samples_per_region,
        random_seed,
    )
    if shared_cache is not None:
        return shared_cache

    data = download_era5_data(
        region_identifier=f"NO{area_number}",
        start_date=date(year, 1, 1).isoformat(),
        end_date=date(year, 12, 31).isoformat(),
        samples_per_region=samples_per_region,
        random_seed=random_seed,
    )
    save_era5_weather_cache(
        area_number,
        year,
        samples_per_region,
        random_seed,
        data,
    )
    return data


@st.cache_data(
    ttl="1d",
    max_entries=25,
    show_spinner="Loading regional weather data...",
)
def load_weather_for_region(region_code: str, year: int) -> pd.DataFrame:
    """Load ERA5 weather for one NVE region, reusing cached region data."""
    if region_code not in REGION_CODES:
        raise ValueError(f"Unknown NVE region: {region_code}")

    return download_era5_data(
        region_identifier=region_code,
        start_date=date(year, 1, 1).isoformat(),
        end_date=date(year, 12, 31).isoformat(),
        samples_per_region=MAP_WEATHER_SAMPLES_PER_REGION,
        random_seed=42,
    )
