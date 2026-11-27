import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import requests
from pymongo.errors import ServerSelectionTimeoutError

from utils.mongo_data import connect_mongodb
from utils.nve_data import summarize_water_area_filling
from utils.part3_analysis import (
    align_weekly_weather_and_reservoir,
    plot_weather_anomalies_plotly,
    plot_weather_satv_plotly,
)
from utils.part3_data import REGION_CODES, REGION_IDENTIFIER_MAP, load_nve_regions
from utils.part3_streamlit import (
    load_reservoir_data_for_app,
    load_weather_for_region,
    select_electricity_area,
)
from utils.part4_data import river_lag_reservoir_forecast


class WeatherAnalysisTests(unittest.TestCase):
    def test_nve_regions_include_east_and_map_to_all_price_areas(self):
        regions = load_nve_regions()
        geojson_path = (
            Path(__file__).resolve().parents[1] / "data" / "NVE_Region.geojson"
        )
        geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
        geojson_codes = {
            feature["properties"]["REGION"] for feature in geojson["features"]
        }
        mapped_regions = {
            region_code
            for region_codes in REGION_IDENTIFIER_MAP.values()
            for region_code in region_codes
        }

        self.assertEqual(set(regions.index), set(REGION_CODES))
        self.assertEqual(set(REGION_CODES), {"RM", "RN", "RS", "RV", "R\u00D8"})
        self.assertEqual(regions.loc["R\u00D8", "REGIONNAVN"], "Region \u00D8st")
        self.assertEqual(REGION_IDENTIFIER_MAP["NO1"], ("RS", "R\u00D8"))
        self.assertEqual(REGION_IDENTIFIER_MAP["NO4"], ("RM", "RN"))
        self.assertEqual(geojson_codes, set(REGION_CODES))
        self.assertEqual(mapped_regions, set(REGION_CODES))

    def test_water_area_summary_uses_the_three_individual_vass_series(self):
        data = pd.DataFrame({
            "omrType": ["VASS", "VASS", "VASS", "VASS", "NO"],
            "omrnr": [1, 1, 2, 3, 0],
            "fyllingsgrad": [0.4, 0.6, 0.7, 0.8, 0.99],
            "kapasitet_TWh": [10.0, 10.0, 20.0, 30.0, 100.0],
            "fylling_TWh": [4.0, 6.0, 14.0, 24.0, 99.0],
        })

        summary = summarize_water_area_filling(data)

        self.assertEqual(summary["Water area"].tolist(), [
            "VASS 1",
            "VASS 2",
            "VASS 3",
        ])
        self.assertEqual(summary["filling_pct"].tolist(), [50.0, 70.0, 80.0])
        self.assertEqual(summary["capacity_TWh"].tolist(), [10.0, 20.0, 30.0])

    def test_map_weather_loader_uses_a_single_nve_region(self):
        load_weather_for_region.clear()
        weather = pd.DataFrame({"temperature_2m": [2.0]})
        with patch(
            "utils.part3_streamlit.download_era5_data",
            return_value=weather,
        ) as download:
            result = load_weather_for_region("R\u00D8", 2024)

        self.assertIs(result, weather)
        download.assert_called_once_with(
            region_identifier="R\u00D8",
            start_date="2024-01-01",
            end_date="2024-12-31",
            samples_per_region=5,
            random_seed=42,
        )
        load_weather_for_region.clear()

    def test_weekly_alignment_converts_utc_to_naive_norwegian_weeks(self):
        times = pd.date_range(
            "2024-01-01",
            periods=28 * 24,
            freq="h",
            tz="UTC",
        )
        weather = pd.DataFrame({
            "time": times,
            "temperature_2m": np.linspace(-4, 8, len(times)),
        })
        reservoir = pd.Series(
            [0.45, 0.48, 0.51, 0.54],
            index=pd.date_range("2024-01-07", periods=4, freq="7D"),
        )

        aligned = align_weekly_weather_and_reservoir(
            weather,
            reservoir,
            "temperature_2m",
        )

        self.assertEqual(len(aligned), 4)
        self.assertIsNone(aligned.index.tz)
        self.assertTrue(aligned.notna().all().all())

    def test_lof_accepts_precipitation_as_the_selected_property(self):
        rng = np.random.default_rng(42)
        precipitation = np.abs(rng.normal(0.5, 0.2, 120))
        precipitation[-1] = 25.0
        weather = pd.DataFrame({
            "time": pd.date_range("2024-01-01", periods=120, freq="h", tz="UTC"),
            "precipitation": precipitation,
        })

        figure, summary, anomalies = plot_weather_anomalies_plotly(
            weather,
            value_column="precipitation",
            property_name="Precipitation",
            unit="mm",
        )

        self.assertEqual(summary["observations"], 120)
        self.assertEqual(figure.layout.yaxis.title.text, "Precipitation (mm)")
        self.assertIn("precipitation", anomalies.columns)

    def test_satv_accepts_temperature_without_zero_clamping(self):
        rng = np.random.default_rng(7)
        temperature = rng.normal(-2.0, 1.0, 120)
        temperature[-1] = -25.0
        weather = pd.DataFrame({
            "time": pd.date_range("2024-01-01", periods=120, freq="h", tz="UTC"),
            "temperature_2m": temperature,
        })

        figure, summary, outliers = plot_weather_satv_plotly(
            weather,
            value_column="temperature_2m",
            property_name="Temperature",
            unit="deg C",
            frequency_cutoff=12,
            n_standard_deviations=3.0,
            clamp_lower_zero=False,
        )

        self.assertEqual(figure.layout.yaxis.title.text, "Temperature (deg C)")
        self.assertGreaterEqual(summary["outliers"], 1)
        self.assertTrue((outliers["lower_limit"] < 0).any())

    def test_official_price_area_geojson_contains_all_five_areas(self):
        geojson_path = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "NVE_Budomraade.geojson"
        )
        geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
        areas = {
            feature["properties"]["budomr"].replace(" ", "")
            for feature in geojson["features"]
        }

        self.assertEqual(areas, {"NO1", "NO2", "NO3", "NO4", "NO5"})
        self.assertEqual(len(geojson["features"]), 5)

    def test_price_area_map_selection_syncs_forecast_area(self):
        data = pd.DataFrame({
            "omrType": ["EL"] * 5,
            "omrnr": [1, 2, 3, 4, 5],
        })
        session_state = {
            "selected_price_area": "NO4",
            "part4_forecast_area": 1,
        }
        with (
            patch(
                "utils.part3_streamlit.load_reservoir_data_for_app",
                return_value=data,
            ),
            patch(
                "utils.part3_streamlit.st.session_state",
                session_state,
            ),
            patch(
                "utils.part3_streamlit.st.selectbox",
                side_effect=lambda label, options, index, **kwargs: options[index],
            ),
        ):
            _, selected_area = select_electricity_area("part4_forecast")

        self.assertEqual(selected_area, 4)
        self.assertEqual(session_state["part4_forecast_area"], 4)
        self.assertEqual(
            session_state["part4_forecast_selected_map_price_area"],
            "NO4",
        )


class RiverForecastTests(unittest.TestCase):
    def setUp(self):
        self.index = pd.date_range("2018-01-01", periods=72, freq="MS")
        self.filling = pd.Series(
            0.5 + 0.1 * np.sin(np.arange(72) * 2 * np.pi / 12),
            index=self.index,
        )
        self.currency = pd.Series(
            np.linspace(1.0, 1.3, 72),
            index=self.index,
        )

    def test_forecast_uses_exogenous_series_and_returns_bounded_intervals(self):
        forecast, confidence = river_lag_reservoir_forecast(
            self.filling,
            history_months=72,
            forecast_horizon=6,
            lag_months=6,
            exogenous=self.currency,
        )

        self.assertEqual(len(forecast), 6)
        self.assertEqual(len(confidence), 6)
        self.assertEqual(forecast.index[0], pd.Timestamp("2024-01-01"))
        self.assertTrue(forecast.between(0.0, 1.0).all())
        self.assertTrue(confidence["lower_95"].le(confidence["upper_95"]).all())

    def test_forecast_reports_exogenous_coverage_gaps(self):
        incomplete_currency = pd.Series(
            [1.1],
            index=[pd.Timestamp("2018-01-01")],
        )

        with self.assertRaisesRegex(ValueError, "does not cover the training period"):
            river_lag_reservoir_forecast(
                self.filling,
                history_months=72,
                forecast_horizon=6,
                lag_months=6,
                exogenous=incomplete_currency,
            )

    def test_forecast_skips_missing_filling_values(self):
        filling_with_gaps = self.filling.copy()
        filling_with_gaps.iloc[[5, 27, 44]] = np.nan

        forecast, _ = river_lag_reservoir_forecast(
            filling_with_gaps,
            history_months=72,
            forecast_horizon=6,
            lag_months=6,
        )

        self.assertEqual(len(forecast), 6)
        self.assertTrue(np.isfinite(forecast.to_numpy()).all())


class ConnectionHandlingTests(unittest.TestCase):
    def test_nve_connection_failure_is_reported_to_the_user(self):
        with (
            patch(
                "utils.part3_streamlit.load_reservoir_data",
                side_effect=requests.ConnectionError("offline"),
            ),
            patch("utils.part3_streamlit.st.error") as show_error,
            patch(
                "utils.part3_streamlit.st.stop",
                side_effect=RuntimeError("stopped"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "stopped"):
                load_reservoir_data_for_app()

        self.assertIn(
            "Could not load Magasinstatistikk data",
            show_error.call_args.args[0],
        )

    def test_mongodb_connection_failure_has_a_clear_error(self):
        client = MagicMock()
        client.admin.command.side_effect = ServerSelectionTimeoutError("offline")

        with (
            patch("utils.mongo_data._mongodb_uri", return_value="mongodb://unavailable"),
            patch("utils.mongo_data.MongoClient", return_value=client),
        ):
            with self.assertRaisesRegex(RuntimeError, "Could not connect to MongoDB Atlas"):
                connect_mongodb()

        client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
