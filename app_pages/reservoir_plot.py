import pandas as pd
import plotly.express as px
import streamlit as st
from utils.nve_data import AREA_TYPE_LABELS
from utils.part3_streamlit import load_reservoir_data_for_app
from utils.plot_theme import style_nmbu_figure


def load_data():
	"""Load reservoir data and add percentage-based display columns."""
	data = load_reservoir_data_for_app().copy()

	# Convert decimal values to percentages for easier interpretation.
	data["fyllingsgrad_prosent"] = data["fyllingsgrad"] * 100
	data["endring_fyllingsgrad_prosent"] = data["endring_fyllingsgrad"] * 100
	return data

# Add a title and description for the interactive plotting page.
st.title("Interactive plotting")
st.write("Explore changes in reservoir levels over time.")

# Load the data using Streamlit caching to avoid reading the file repeatedly.
data = load_data()

# Create selection widgets for the user to filter the data.
area_type_options = sorted(data["omrType"].unique())
selected_area_type = st.selectbox(
	"Area type",
	area_type_options,
	format_func=lambda value: AREA_TYPE_LABELS.get(value, value),
)
area_options = sorted(
	data.loc[data["omrType"] == selected_area_type, "omrnr"].unique()
)
selected_area = st.selectbox("Area number", area_options)

year_options = sorted(data["iso_aar"].unique(), reverse=True)
selected_year = st.selectbox("Year", year_options)

# Map readable measurement names to the corresponding dataframe columns.
measure_options = {
	"Filling level (%)": "fyllingsgrad_prosent",
	"Filled amount (TWh)": "fylling_TWh",
	"Change from previous week (%)": "endring_fyllingsgrad_prosent",
}

# Allow the user to select one measurement or view all measurements together.
selected_measure = st.selectbox(
	"Measure",
	["All measurements", *measure_options],
)

# Filter the data based on the selected area and year.
filtered_data = data[
	(data["omrType"] == selected_area_type)
	& (data["omrnr"] == selected_area)
	& (data["iso_aar"] == selected_year)
].sort_values("dato_Id")

if filtered_data.empty:
	st.info("No data is available for the selected area and year.")
	st.stop()

# Create the month choices available for the selected area and year.
month_options = sorted(
	filtered_data["dato_Id"].dt.to_period("M").astype(str).unique()
)

# Select a month range, starting with the first available month by default.
selected_months = st.select_slider(
	"Month range",
	options=month_options,
	value=(month_options[0], month_options[0]),
)

# Keep observations inside the selected month range.
filtered_data = filtered_data[
	filtered_data["dato_Id"].dt.to_period("M").astype(str).between(
		selected_months[0], selected_months[1]
	)
]

# Create a plot containing all measurements if that option was selected.
if selected_measure == "All measurements":
	figure = px.line(
		filtered_data,
		x="dato_Id",
		y=list(measure_options.values()),
		markers=True,
		labels={"dato_Id": "Date", "value": "Measurement"},
		title=(
			f"All measurements - {AREA_TYPE_LABELS.get(selected_area_type, selected_area_type)} "
			f"{selected_area}, {selected_year}"
		),
	)
else:
	# Otherwise, create a plot for the selected measurement.
	figure = px.line(
		filtered_data,
		x="dato_Id",
		y=measure_options[selected_measure],
		markers=True,
		labels={
			"dato_Id": "Date",
			measure_options[selected_measure]: selected_measure,
		},
		title=(
			f"{selected_measure} - {AREA_TYPE_LABELS.get(selected_area_type, selected_area_type)} "
			f"{selected_area}, {selected_year}"
		),
	)

# Apply consistent formatting to make the chart easier to read.
style_nmbu_figure(figure, height=600)
figure.update_layout(hovermode="x unified")

# Display the interactive Plotly chart directly in Streamlit.
st.plotly_chart(figure, width="stretch")
