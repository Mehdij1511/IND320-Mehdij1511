import requests
import pandas as pd
import streamlit as st


NVE_DATA_URL = (
    "https://biapi.nve.no/magasinstatistikk/api/"
    "Magasinstatistikk/HentOffentligData"
)

AREA_TYPE_LABELS = {
	"EL": "Electricity region",
	"NO": "Norway",
	"VASS": "Watercourse",
}

VASS_AREA_DESCRIPTIONS = {
	1: "Eastern Norway, Agder and parts of Rogaland",
	2: "The rest of Rogaland and most of Vestland",
	3: "Møre og Romsdal, Trøndelag and Northern Norway",
}


def _cache_data(function):
	"""Use Streamlit caching only when a Streamlit runtime is available."""
	if st.runtime.exists():
		return st.cache_data(ttl=3600)(function)
	return function


@_cache_data
def load_reservoir_data() -> pd.DataFrame:
	"""Fetch public reservoir observations from NVE."""
	response = requests.get(NVE_DATA_URL, timeout=30)
	response.raise_for_status()
	data = pd.DataFrame(response.json())

	if data.empty:
		raise ValueError("NVE API returned no reservoir observations.")

	data["dato_Id"] = pd.to_datetime(data["dato_Id"], errors="raise")
	return data


def summarize_water_area_filling(data: pd.DataFrame) -> pd.DataFrame:
	"""Return annual mean filling for each of NVE's three VASS areas."""
	required_columns = {
		"omrType",
		"omrnr",
		"fyllingsgrad",
		"kapasitet_TWh",
		"fylling_TWh",
	}
	missing_columns = required_columns.difference(data.columns)
	if missing_columns:
		raise ValueError(
			f"NVE data is missing columns: {sorted(missing_columns)}"
		)

	water_rows = data.loc[
		data["omrType"].eq("VASS"),
		["omrnr", "fyllingsgrad", "kapasitet_TWh", "fylling_TWh"],
	].copy()
	water_rows["omrnr"] = pd.to_numeric(water_rows["omrnr"], errors="coerce")
	summary = (
		water_rows.dropna(subset=["omrnr"])
		.groupby("omrnr", as_index=True)
		.agg(
			filling_pct=("fyllingsgrad", "mean"),
			capacity_TWh=("kapasitet_TWh", "mean"),
			filling_TWh=("fylling_TWh", "mean"),
		)
		.reindex(VASS_AREA_DESCRIPTIONS)
		.rename_axis("Area ID")
		.reset_index()
	)
	summary["Water area"] = summary["Area ID"].map(
		lambda area_id: f"VASS {int(area_id)}"
	)
	summary["Coverage"] = summary["Area ID"].map(VASS_AREA_DESCRIPTIONS)
	summary["filling_pct"] *= 100
	return summary
