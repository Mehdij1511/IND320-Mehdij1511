import json
from pathlib import Path

import pandas as pd

import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from shapely.geometry import MultiPolygon, mapping, shape
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from utils.nve_data import load_reservoir_data, summarize_water_area_filling
from utils.part3_data import REGION_CODES
from utils.part3_streamlit import load_weather_for_region
from utils.plot_theme import style_nmbu_figure


PRICE_AREA_CHART_REVISION_KEY = "price_area_map_revision"

# This page renders official price-area polygons, NVE office regions, and
# VASS as a clickable schematic, storing selections in session state.
st.title("Reservoir area map")
st.write("Inspect price areas and NVE regions, and share selections across the app.")


def normalize_region_code(value):
    if not isinstance(value, str):
        return None
    return value.replace("\ufffd", "\u00d8")


@st.cache_data(show_spinner=False, max_entries=1)
def load_price_area_geojson(path: str) -> dict:
    with Path(path).open(encoding="utf-8") as geojson_file:
        geojson = json.load(geojson_file)
    if not isinstance(geojson, dict) or not isinstance(
        geojson.get("features"), list
    ):
        raise ValueError("NVE price-area GeoJSON is not a FeatureCollection.")

    expected_price_areas = {f"NO{number}" for number in range(1, 6)}
    price_area_codes = set()
    for feature in geojson["features"]:
        properties = feature.get("properties")
        area_name = properties.get("budomr") if isinstance(properties, dict) else None
        if not isinstance(area_name, str):
            raise ValueError("NVE price-area GeoJSON contains an invalid area name.")
        area_code = area_name.replace(" ", "")
        if area_code not in expected_price_areas:
            raise ValueError(f"Unexpected NVE price area in GeoJSON: {area_name}")
        feature["properties"]["price_area"] = area_code

        geometry = shape(feature["geometry"])
        # Plotly's spherical projection expects clockwise exterior rings.
        if geometry.geom_type == "Polygon":
            feature["geometry"] = mapping(orient(geometry, sign=-1.0))
        elif geometry.geom_type == "MultiPolygon":
            feature["geometry"] = mapping(MultiPolygon([
                orient(polygon, sign=-1.0)
                for polygon in geometry.geoms
            ]))
        else:
            raise ValueError(
                f"Unsupported price-area geometry: {geometry.geom_type}"
            )
        price_area_codes.add(area_code)

    if price_area_codes != expected_price_areas:
        raise ValueError("NVE price-area GeoJSON must contain NO1 through NO5.")
    return geojson


@st.cache_data(show_spinner=False, max_entries=1)
def build_vass_geojson(price_area_path: str) -> dict:
    """Group NO1-NO5 polygons into the three NVE VASS watercourse regions."""
    price_area_geojson = load_price_area_geojson(price_area_path)
    geometries_by_code = {
        feature["properties"]["price_area"]: shape(feature["geometry"])
        for feature in price_area_geojson["features"]
    }
    vass_groups = {
        1: ("NO1", "NO2"),
        2: ("NO5",),
        3: ("NO3", "NO4"),
    }
    features = []
    for area_id, codes in vass_groups.items():
        merged = unary_union([geometries_by_code[code] for code in codes])
        if merged.geom_type == "Polygon":
            oriented = orient(merged, sign=-1.0)
        elif merged.geom_type == "MultiPolygon":
            oriented = MultiPolygon([
                orient(polygon, sign=-1.0)
                for polygon in merged.geoms
            ])
        else:
            raise ValueError(f"Unsupported VASS geometry: {merged.geom_type}")
        features.append({
            "type": "Feature",
            "properties": {
                "area_id": area_id,
                "water_area": f"VASS {area_id}",
            },
            "geometry": mapping(oriented),
        })
    return {"type": "FeatureCollection", "features": features}


# Keep the layer and weather property in one selector, with no separate
# weather-year selector because the map currently uses the completed 2024 year.
color_by = st.selectbox(
    "Colour areas by",
    [
        "Price area filling",
        "Water area filling",
        "Temperature (2024)",
        "Precipitation (2024)",
    ],
)
weather_property = {
    "Temperature (2024)": "Temperature",
    "Precipitation (2024)": "Precipitation",
}.get(color_by)
is_weather_layer = weather_property is not None
weather_year = 2024

try:
    map_reservoirs = load_reservoir_data()
except (requests.RequestException, RuntimeError, ValueError) as error:
    st.error(f"Could not load Magasinstatistikk data: {error}")
    st.stop()
time_options = sorted(map_reservoirs["iso_aar"].dropna().unique(), reverse=True)
if not time_options:
    st.error("Magasinstatistikk contains no years to display.")
    st.stop()
selected_year = st.session_state.get("selected_map_year", time_options[0])
if selected_year not in time_options:
    selected_year = time_options[0]
st.session_state["selected_map_year"] = selected_year
if is_weather_layer:
    st.caption(
        "ERA5 weather data is for 2024. Each regional value uses five fixed "
        "sample locations for faster loading and is cached for later visits."
    )
    weather_period_options = [
        "Full year (2024)",
        "Jan 2024",
        "Feb 2024",
        "Mar 2024",
        "Apr 2024",
        "May 2024",
        "Jun 2024",
        "Jul 2024",
        "Aug 2024",
        "Sep 2024",
        "Oct 2024",
        "Nov 2024",
        "Dec 2024",
    ]
    selected_weather_period = st.selectbox(
        "Weather aggregation period",
        weather_period_options,
        key="selected_map_weather_period",
    )
else:
    selected_year = st.selectbox(
        "Year",
        time_options,
        index=time_options.index(selected_year),
    )
    st.session_state["selected_map_year"] = selected_year

try:
    year_data = map_reservoirs[map_reservoirs["iso_aar"] == selected_year].copy()
except (RuntimeError, ValueError) as error:
    st.error(f"Could not load Magasinstatistikk data: {error}")
    st.stop()
year_data["filling_pct"] = year_data["fyllingsgrad"] * 100

area_values = {}
value_sources = {}
water_area_summary = pd.DataFrame()

# Average each relevant Magasinstatistikk series for the selected year.
if color_by == "Price area filling":
    price_area_path = (
        Path(__file__).resolve().parents[1] / "data" / "NVE_Budomraade.geojson"
    )
    try:
        price_area_geojson = load_price_area_geojson(str(price_area_path))
    except (OSError, json.JSONDecodeError, ValueError) as error:
        st.error(f"Could not load NVE price-area boundaries: {error}")
        st.stop()
    price_area_codes = {
        feature["properties"]["price_area"]
        for feature in price_area_geojson["features"]
    }

    price_area_rows = []
    for area_number in range(1, 6):
        values = year_data[
            (year_data["omrType"] == "EL")
            & (year_data["omrnr"] == area_number)
        ]["filling_pct"]
        value = float(values.mean()) if not values.empty else None
        price_area_rows.append({
            "price_area": f"NO{area_number}",
            "value": value,
            "value_source": (
                f"Magasinstatistikk NO{area_number} annual mean"
                if value is not None
                else "Magasinstatistikk value unavailable"
            ),
        })

    price_area_data = pd.DataFrame(price_area_rows)
    price_area_lookups = price_area_data.set_index("price_area").to_dict("index")
    for feature in price_area_geojson["features"]:
        values = price_area_lookups[feature["properties"]["price_area"]]
        feature["properties"]["value"] = values["value"]
        feature["properties"]["value_source"] = values["value_source"]

    figure = px.choropleth(
        price_area_data,
        geojson=price_area_geojson,
        locations="price_area",
        featureidkey="properties.price_area",
        color="value",
        hover_name="price_area",
        hover_data={"value": ":.1f", "value_source": True},
        labels={"value": "Filling level (%)"},
        title=f"Magasinstatistikk price-area filling - {selected_year}",
    )
    figure.update_geos(fitbounds="locations", visible=False)

    selected_price_area = st.session_state.get("selected_price_area")
    chart_revision = st.session_state.get(PRICE_AREA_CHART_REVISION_KEY, 0)
    selected_feature = next(
        (
            feature
            for feature in price_area_geojson["features"]
            if feature["properties"]["price_area"] == selected_price_area
        ),
        None,
    )
    if selected_feature:
        geometry = selected_feature["geometry"]
        if geometry["type"] == "Polygon":
            rings = geometry["coordinates"]
        elif geometry["type"] == "MultiPolygon":
            rings = [
                ring
                for polygon in geometry["coordinates"]
                for ring in polygon
            ]
        else:
            st.error(
                f"Unsupported price-area geometry: {geometry['type']}"
            )
            st.stop()
        outline_lons = []
        outline_lats = []
        for ring in rings:
            outline_lons.extend([point[0] for point in ring] + [None])
            outline_lats.extend([point[1] for point in ring] + [None])
        figure.add_trace(go.Scattergeo(
            lon=outline_lons,
            lat=outline_lats,
            mode="lines",
            line={"width": 5, "color": "#DB003A"},
            name=f"Selected: {selected_price_area}",
            hoverinfo="skip",
        ))
    style_nmbu_figure(figure, height=600)
    figure.update_layout(clickmode="event+select")
    st.caption(
        "Price-area boundaries are from NVE's official bidding-area GeoJSON. "
        "Filling is the selected year's mean of Magasinstatistikk observations."
    )
    selection = st.plotly_chart(
        figure,
        width="stretch",
        key=f"price_area_map_{chart_revision}",
        on_select="rerun",
        selection_mode="points",
    )
    selected_points = (
        selection.selection.points
        if hasattr(selection, "selection")
        else []
    )
    if selected_points:
        clicked_area = selected_points[-1].get("location")
        if (
            isinstance(clicked_area, str)
            and clicked_area in price_area_codes
            and (
                clicked_area != selected_price_area
                or "selected_nve_region" in st.session_state
            )
        ):
            st.session_state["selected_price_area"] = clicked_area
            st.session_state.pop("selected_nve_region", None)
            st.session_state[PRICE_AREA_CHART_REVISION_KEY] = chart_revision + 1
            st.rerun()

    if selected_price_area in price_area_codes:
        st.success(f"Selected price area: {selected_price_area}")
    st.markdown(
        "[Boundary source: NVE Nettomraader, Budomraade layer]"
        "(https://kart.nve.no/enterprise/rest/services/Nettomraader/MapServer/0)"
    )
    st.dataframe(
        price_area_data.rename(columns={
            "price_area": "Price area",
            "value": "Mean filling (%)",
            "value_source": "Value source",
        }),
        hide_index=True,
        width="stretch",
        column_config={
            "Mean filling (%)": st.column_config.NumberColumn(format="%.1f"),
        },
    )
    st.stop()
elif color_by == "Water area filling":
    water_area_summary = summarize_water_area_filling(year_data)
    price_area_path = (
        Path(__file__).resolve().parents[1] / "data" / "NVE_Budomraade.geojson"
    )
    try:
        vass_geojson = build_vass_geojson(str(price_area_path))
    except (OSError, json.JSONDecodeError, ValueError) as error:
        st.error(f"Could not build VASS area boundaries: {error}")
        st.stop()

    selected_area_id = st.session_state.get("selected_vass_area_id", 1)
    if selected_area_id not in {1, 2, 3}:
        selected_area_id = 1
        st.session_state["selected_vass_area_id"] = selected_area_id

    vass_figure = px.choropleth(
        water_area_summary,
        geojson=vass_geojson,
        locations="Water area",
        featureidkey="properties.water_area",
        color="filling_pct",
        hover_name="Water area",
        hover_data={
            "filling_pct": ":.1f",
            "capacity_TWh": ":.2f",
            "filling_TWh": ":.2f",
            "Coverage": True,
        },
        labels={"filling_pct": "Filling level (%)"},
        title=f"Water area filling by VASS region - {selected_year}",
    )
    vass_figure.update_geos(fitbounds="locations", visible=False)

    selected_vass_label = f"VASS {selected_area_id}"
    selected_feature = next(
        (
            feature
            for feature in vass_geojson["features"]
            if feature["properties"]["water_area"] == selected_vass_label
        ),
        None,
    )
    if selected_feature:
        geometry = selected_feature["geometry"]
        if geometry["type"] == "Polygon":
            rings = geometry["coordinates"]
        else:
            rings = [
                ring
                for polygon in geometry["coordinates"]
                for ring in polygon
            ]
        outline_lons = []
        outline_lats = []
        for ring in rings:
            outline_lons.extend([point[0] for point in ring] + [None])
            outline_lats.extend([point[1] for point in ring] + [None])
        vass_figure.add_trace(go.Scattergeo(
            lon=outline_lons,
            lat=outline_lats,
            mode="lines",
            line={"width": 5, "color": "#DB003A"},
            name=f"Selected: {selected_vass_label}",
            hoverinfo="skip",
        ))

    style_nmbu_figure(vass_figure, height=600)
    vass_figure.update_layout(clickmode="event+select")
    st.caption(
        "VASS regions are rendered as GeoJSON polygons grouped from NVE's "
        "official price-area boundaries (VASS 1: NO1+NO2, VASS 2: NO5, "
        "VASS 3: NO3+NO4). Click an area to highlight and inspect it."
    )
    selection = st.plotly_chart(
        vass_figure,
        width="stretch",
        key=f"vass_interactive_map_{selected_area_id}",
        on_select="rerun",
        selection_mode="points",
    )
    selected_points = (
        selection.selection.points
        if hasattr(selection, "selection")
        else []
    )
    if selected_points:
        clicked_label = selected_points[-1].get("location")
        if isinstance(clicked_label, str) and clicked_label.startswith("VASS "):
            clicked_area_id = int(clicked_label.split()[-1])
            if clicked_area_id in {1, 2, 3} and clicked_area_id != selected_area_id:
                st.session_state["selected_vass_area_id"] = clicked_area_id
                st.rerun()

    st.success(f"Selected water area: VASS {selected_area_id}")
    selected_row = water_area_summary.loc[
        water_area_summary["Area ID"] == selected_area_id
    ].iloc[0]
    selected_filling = selected_row["filling_pct"]
    filling_label = (
        f"{selected_filling:.1f}%"
        if pd.notna(selected_filling)
        else "No data"
    )
    metric_columns = st.columns(3)
    metric_columns[0].metric(f"VASS {selected_area_id} filling", filling_label)
    metric_columns[1].metric(
        "Mean capacity",
        (
            f"{selected_row['capacity_TWh']:.2f} TWh"
            if pd.notna(selected_row["capacity_TWh"])
            else "No data"
        ),
    )
    metric_columns[2].metric(
        "Mean filling",
        (
            f"{selected_row['filling_TWh']:.2f} TWh"
            if pd.notna(selected_row["filling_TWh"])
            else "No data"
        ),
    )
    st.caption(f"Coverage: {selected_row['Coverage']}")
    st.markdown(
        "[Map source: NVE](https://www.nve.no/nytt-fra-nve/"
        "rapporter-vassmagasinstatistikk/)"
    )
    st.dataframe(
        water_area_summary,
        hide_index=True,
        width="stretch",
        column_config={
            "filling_pct": st.column_config.NumberColumn(
                "Filling level (%)",
                format="%.1f",
            ),
            "capacity_TWh": st.column_config.NumberColumn(
                "Mean capacity (TWh)",
                format="%.2f",
            ),
            "filling_TWh": st.column_config.NumberColumn(
                "Mean filling (TWh)",
                format="%.2f",
            ),
        },
    )
    st.stop()
else:
    st.caption(
        "Weather is summarized directly within each NVE region to avoid "
        "duplicating overlapping electricity-area downloads."
    )
    if st.button("Load weather values for all regions", type="primary"):
        weather_frames = dict(
            st.session_state.get("nve_map_weather_by_region", {})
        )
        if st.session_state.get("nve_map_weather_region_year") != weather_year:
            weather_frames = {}
        progress = st.progress(0)
        status = st.empty()
        failed_regions = []
        for index, region_code in enumerate(REGION_CODES, start=1):
            if region_code in weather_frames:
                progress.progress(index / len(REGION_CODES))
                continue
            status.caption(f"Loading weather for {region_code}...")
            try:
                weather_frames[region_code] = load_weather_for_region(
                    region_code,
                    weather_year,
                )
            except (requests.RequestException, RuntimeError, ValueError) as error:
                st.warning(f"{region_code}: {error}")
                failed_regions.append(region_code)
            progress.progress(index / len(REGION_CODES))
        st.session_state["nve_map_weather_by_region"] = weather_frames
        st.session_state["nve_map_weather_region_year"] = weather_year
        if failed_regions:
            status.caption(
                "Some regions could not be loaded: "
                + ", ".join(failed_regions)
            )
        else:
            status.caption("Weather values loaded for all five regions.")

    weather_frames = st.session_state.get("nve_map_weather_by_region", {})
    if st.session_state.get("nve_map_weather_region_year") != weather_year:
        weather_frames = {}
    selected_month_index = weather_period_options.index(selected_weather_period)
    for region_code in REGION_CODES:
        weather = weather_frames.get(region_code)
        if weather is None:
            continue
        filtered_weather = weather
        if selected_month_index > 0 and "time" in weather.columns:
            times = pd.to_datetime(weather["time"], utc=True, errors="coerce")
            filtered_weather = weather.loc[times.dt.month == selected_month_index]
        property_column = (
            "temperature_2m"
            if weather_property == "Temperature"
            else "precipitation"
        )
        numeric = filtered_weather[property_column].dropna()
        area_values[region_code] = (
            float(numeric.mean()) if not numeric.empty else None
        )
        value_sources[region_code] = (
            f"{region_code} ERA5 mean ({selected_weather_period})"
            if not numeric.empty
            else "Weather data unavailable"
        )
    missing_regions = [
        region
        for region in REGION_CODES
        if area_values.get(region) is None
    ]
    if missing_regions:
        st.info(
            "Weather values are not loaded for "
            + ", ".join(missing_regions)
            + ". Use the button above to load them."
        )

with open("data/NVE_Region.geojson", encoding="utf-8") as geojson_file:
    geojson = json.load(geojson_file)

features = geojson["features"]
for feature in features:
    region = normalize_region_code(feature["properties"].get("REGION"))
    if region == "R\u00d8":
        feature["properties"]["REGION"] = region
        feature["properties"]["REGIONNAVN"] = "Region \u00d8st"
    feature["properties"]["value"] = area_values.get(region)
    feature["properties"]["value_source"] = value_sources.get(region, "Unavailable")
    if pd.isna(feature["properties"]["value"]):
        feature["properties"]["value"] = None

value_label = {
    "Price area filling": "Filling level (%)",
    "Temperature (2024)": "Temperature (deg C)",
    "Precipitation (2024)": "Mean hourly precipitation (mm)",
}[color_by]

# The GeoJSON region code is used as the Plotly location key.
figure = px.choropleth(
    [feature["properties"] | {"id": feature["properties"]["REGION"]} for feature in features],
    geojson=geojson,
    locations="id",
    featureidkey="properties.REGION",
    color="value",
    hover_name="REGION",
    hover_data={
        "REGIONNAVN": True,
        "value": ":.1f",
        "value_source": True,
        "id": False,
    },
    labels={"value": value_label},
    title=(
        f"NVE region map - {selected_weather_period}"
        if is_weather_layer
        else f"NVE region map - {selected_year}"
    ),
)
figure.update_geos(fitbounds="locations", visible=False)
style_nmbu_figure(figure, height=600)

selected_region = st.session_state.get("selected_nve_region")
if selected_region:
    selected_feature = next(
        (
            feature
            for feature in features
            if feature["properties"].get("REGION") == selected_region
        ),
        None,
    )
    if selected_feature:
        geometry = selected_feature["geometry"]
        polygons = (
            geometry["coordinates"]
            if geometry["type"] == "Polygon"
            else [polygon for multipolygon in geometry["coordinates"] for polygon in multipolygon]
        )
        outline_lons = []
        outline_lats = []
        for ring in polygons:
            if geometry["type"] == "Polygon":
                coordinates = ring
            else:
                coordinates = ring
            outline_lons.extend([point[0] for point in coordinates] + [None])
            outline_lats.extend([point[1] for point in coordinates] + [None])
        figure.add_trace(go.Scattergeo(
            lon=outline_lons,
            lat=outline_lats,
            mode="lines",
            line={"width": 5, "color": "#DB003A"},
            name=f"Selected: {selected_region}",
            hoverinfo="skip",
        ))

# A Plotly point selection reruns the page and stores the chosen region.
selection = st.plotly_chart(
    figure,
    width="stretch",
    key="nve_region_map",
    on_select="rerun",
    selection_mode="points",
)

points = selection.selection.points if hasattr(selection, "selection") else []
if points:
    clicked_region = normalize_region_code(points[0].get("location"))
    if clicked_region and (
        clicked_region != st.session_state.get("selected_nve_region")
        or "selected_price_area" in st.session_state
    ):
        st.session_state["selected_nve_region"] = clicked_region
        st.session_state.pop("selected_price_area", None)
        st.session_state[PRICE_AREA_CHART_REVISION_KEY] = (
            st.session_state.get(PRICE_AREA_CHART_REVISION_KEY, 0) + 1
        )
        st.rerun()

selected_region = st.session_state.get("selected_nve_region")
if selected_region:
    st.success(f"Selected NVE region: {selected_region}")

table_rows = [
    {
        "Region": feature["properties"]["REGION"],
        "Region name": feature["properties"].get("REGIONNAVN"),
        "Value": feature["properties"].get("value"),
        "Value source": feature["properties"].get("value_source"),
    }
    for feature in features
]
st.dataframe(
    pd.DataFrame(table_rows),
    hide_index=True,
    width="stretch",
)
