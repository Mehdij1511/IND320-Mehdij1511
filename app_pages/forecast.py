import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

from utils.part3_streamlit import select_electricity_area
from utils.part4_data import (
    download_norges_bank_rates,
    river_lag_reservoir_forecast,
    sarimax_reservoir_forecast,
)
from utils.plot_theme import style_nmbu_figure


# This page exposes the SARIMAX parameters that were investigated in the
# notebook and plots observed, forecast, and confidence-interval values.
st.title("Reservoir filling forecast")
st.write("Forecast monthly filling with a SARIMAX model.")

# These controls define the model input and forecast output. The defaults
# are the settings found to be a useful balance between result quality
# and runtime in the notebook experiments.
reservoir_data, default_area_number = select_electricity_area(
    "part4_forecast",
)
area_number = default_area_number
history_months = st.slider("Training history (months)", 24, 180, 120)
horizon = st.slider("Forecast horizon (months)", 1, 36, 12)
seasonal_period = st.selectbox("Seasonal period (months)", [12, 6])
exogenous = st.selectbox(
    "Exogenous variable",
    ["None", "Currency EUR/NOK", "Currency USD/NOK"],
)
model_choice = st.selectbox("Forecast model", ["SARIMAX", "River lag regression"])

available_years = sorted(
    reservoir_data["iso_aar"].dropna().astype(int).unique(),
    reverse=True,
)
map_year = st.session_state.get("selected_map_year")
if map_year not in available_years:
    map_year = available_years[0] if available_years else None
if map_year is None:
    st.error("Magasinstatistikk has no training years available.")
    st.stop()
st.caption(
    f"Training data ends in {map_year}, matching the year selected on the area map. "
    "The history-length control determines how many months are used before that date."
)

if st.button("Run forecast", type="primary"):
    # SARIMAX receives one representative series for the selected area.
    area_data = reservoir_data[
        reservoir_data["omrnr"] == area_number
    ].copy()
    area_data["dato_Id"] = pd.to_datetime(area_data["dato_Id"], errors="raise")
    area_data = area_data.loc[
        area_data["dato_Id"] <= pd.Timestamp(int(map_year), 12, 31)
    ].sort_values("dato_Id")
    filling = area_data.set_index("dato_Id")["fyllingsgrad"]
    filling = filling.dropna()
    if filling.empty:
        st.error(f"No filling observations are available for NO{area_number} through {map_year}.")
        st.stop()

    exogenous_series = None
    if exogenous != "None":
        currency = "EUR" if exogenous.endswith("EUR/NOK") else "USD"
        try:
            currency_data = download_norges_bank_rates(
                filling.index.min().date(),
                pd.Timestamp(filling.index.max()).date(),
                [currency],
            )
            exogenous_series = (
                currency_data.set_index("date")["rate_nok"]
                .resample("MS")
                .mean()
            )
        except (requests.RequestException, RuntimeError, ValueError) as error:
            st.error(f"Currency exogenous data could not be loaded: {error}")
            st.stop()
        st.caption(
            "Future currency values use the last observed rate held constant; "
            "the app does not forecast exchange rates."
        )

    try:
        if model_choice == "SARIMAX":
            forecast, confidence = sarimax_reservoir_forecast(
                filling,
                history_months=history_months,
                forecast_horizon=horizon,
                seasonal_period=seasonal_period,
                exogenous=exogenous_series,
            )
        else:
            forecast, confidence = river_lag_reservoir_forecast(
                filling,
                history_months=history_months,
                forecast_horizon=horizon,
                lag_months=seasonal_period,
                exogenous=exogenous_series,
            )
    except (ValueError, RuntimeError, requests.RequestException) as error:
        st.error(f"Could not create the forecast: {error}")
    else:
        # Keep observed history and forecast in the same plot to make the
        # transition to future values clear, and add the model interval.
        historical = filling.resample("MS").mean().tail(history_months)
        figure = go.Figure()
        figure.add_trace(go.Scatter(
            x=historical.index,
            y=historical,
            mode="lines",
            name="Observed",
            line={"color": "#025C4F"},
        ))
        figure.add_trace(go.Scatter(
            x=forecast.index,
            y=forecast,
            mode="lines",
            name="Forecast",
            line={"color": "#5967A6", "dash": "dash"},
        ))
        figure.add_trace(go.Scatter(
            x=pd.concat([confidence["date"], confidence["date"][::-1]]),
            y=pd.concat([
                confidence["upper_95"],
                confidence["lower_95"][::-1],
            ]),
            fill="toself",
            fillcolor="rgba(89, 103, 166, 0.20)",
            line={"color": "rgba(255,255,255,0)"},
            name="95% confidence interval",
            hoverinfo="skip",
        ))
        frames = []
        for step in range(1, len(forecast) + 1):
            step_dates = forecast.index[:step]
            step_confidence = confidence.iloc[:step]
            frames.append(go.Frame(
                name=str(step),
                data=[
                    go.Scatter(x=step_dates, y=forecast.iloc[:step]),
                    go.Scatter(
                        x=pd.concat([
                            step_confidence["date"],
                            step_confidence["date"][::-1],
                        ]),
                        y=pd.concat([
                            step_confidence["upper_95"],
                            step_confidence["lower_95"][::-1],
                        ]),
                    ),
                ],
                traces=[1, 2],
            ))
        figure.frames = frames
        figure.update_layout(
            title=f"NO{area_number} reservoir filling forecast",
            xaxis_title="Date",
            yaxis_title="Filling level",
            updatemenus=[{
                "type": "buttons",
                "buttons": [
                    {
                        "label": "Play",
                        "method": "animate",
                        "args": [
                            None,
                            {
                                "frame": {"duration": 350, "redraw": True},
                                "fromcurrent": False,
                                "transition": {"duration": 0},
                            },
                        ],
                    },
                    {
                        "label": "Pause",
                        "method": "animate",
                        "args": [
                            [None],
                            {
                                "frame": {"duration": 0, "redraw": False},
                                "mode": "immediate",
                                "transition": {"duration": 0},
                            },
                        ],
                    },
                ],
            }],
            sliders=[{
                "active": max(0, len(frames) - 1),
                "currentvalue": {"prefix": "Forecast month: "},
                "steps": [
                    {
                        "label": str(step),
                        "method": "animate",
                        "args": [
                            [str(step)],
                            {
                                "mode": "immediate",
                                "frame": {"duration": 0, "redraw": True},
                                "transition": {"duration": 0},
                            },
                        ],
                    }
                    for step in range(1, len(frames) + 1)
                ],
            }],
        )
        style_nmbu_figure(figure, height=600)
        st.plotly_chart(figure, width="stretch")
        st.dataframe(confidence, hide_index=True, width="stretch")
