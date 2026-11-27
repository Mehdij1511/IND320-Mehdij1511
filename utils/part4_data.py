from datetime import date
from io import StringIO

import pandas as pd
import numpy as np
import requests
import statsmodels.api as sm
import streamlit as st
from river import linear_model, preprocessing


NORGES_BANK_URL = "https://data.norges-bank.no/api/data/EXR/B.{currencies}.NOK.SP"


@st.cache_data(ttl="1d", max_entries=20)
def download_norges_bank_rates(
    start_date: date,
    end_date: date,
    currencies: list[str] | tuple[str, ...] = ("EUR", "USD"),
) -> pd.DataFrame:
    """Download and clean one or more Norges Bank exchange-rate series.

    The API receives the currency codes in the SDMX-style series format and
    returns semicolon-separated observations. The function normalises the
    date, NOK rate, and currency fields into a long-format DataFrame.
    """
    currency_codes = sorted({code.strip().upper() for code in currencies if code.strip()})
    if not currency_codes:
        raise ValueError("Select at least one currency.")
    if end_date < start_date:
        raise ValueError("End date must not be before start date.")

    currency_expression = "+".join(currency_codes)
    url = NORGES_BANK_URL.format(currencies=currency_expression)
    params = {
        "startPeriod": start_date.isoformat(),
        "endPeriod": end_date.isoformat(),
        "format": "csv",
        "locale": "en",
    }
    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()

    data = pd.read_csv(StringIO(response.text), sep=";", dtype=str)
    if data.empty:
        raise RuntimeError("Norges Bank returned no exchange-rate observations.")

    date_column = next(
        (name for name in ("TIME_PERIOD", "TIME_PERIOD_NAME") if name in data.columns),
        None,
    )
    if date_column is None:
        date_column = "TIME_PERIOD" if "TIME_PERIOD" in data.columns else data.columns[0]
    if "OBS_VALUE" not in data.columns:
        raise RuntimeError("Norges Bank response has an unexpected format.")

    currency_column = "SERIES" if "SERIES" in data.columns else None
    frame = pd.DataFrame()
    frame["date"] = pd.to_datetime(data[date_column], errors="coerce").dt.normalize()
    frame["rate_nok"] = pd.to_numeric(
        data["OBS_VALUE"].astype(str).str.replace(",", ".", regex=False),
        errors="coerce",
    )

    if "BASE_CUR" in data.columns:
        frame["currency"] = data["BASE_CUR"].astype(str)
    elif currency_column and "SERIES" in data.columns:
        frame["currency"] = data["SERIES"].astype(str).str.extract(r"\.([A-Z]{3})\.")[0]
    else:
        frame["currency"] = currency_expression

    frame = frame.dropna(subset=["date", "rate_nok", "currency"])
    if frame.empty:
        raise RuntimeError("Norges Bank returned no valid exchange-rate observations.")
    return frame.sort_values(["currency", "date"]).reset_index(drop=True)


@st.cache_data(ttl="1d", max_entries=20)
def sarimax_reservoir_forecast(
    filling: pd.Series,
    history_months: int = 120,
    forecast_horizon: int = 12,
    seasonal_period: int = 12,
    exogenous: pd.Series | None = None,
) -> tuple[pd.Series, pd.DataFrame]:
    """Forecast reservoir filling with a monthly seasonal SARIMAX model.

    Weekly NVE observations are converted to month-start observations before
    modelling. The function supports a configurable training history, forecast
    horizon, and optional exogenous monthly series, and returns 95 percent
    confidence intervals in addition to the forecast.
    """
    if history_months < 24:
        raise ValueError("Use at least 24 months of history.")
    if not 1 <= forecast_horizon <= 36:
        raise ValueError("Forecast horizon must be between 1 and 36 months.")
    if seasonal_period < 2:
        raise ValueError("Seasonal period must be at least two.")

    monthly = (
        pd.Series(filling, name="filling")
        .astype(float)
        .resample("MS")
        .mean()
        .dropna()
        .tail(history_months)
    )
    if len(monthly) < max(24, seasonal_period * 2):
        raise ValueError("The selected history is too short for seasonal forecasting.")

    exog_train = None
    exog_forecast = None
    if exogenous is not None:
        exog = pd.Series(exogenous, name="exogenous").astype(float).resample("MS").mean()
        exog = exog.reindex(monthly.index)
        if exog.notna().sum() < 2 or exog.isna().iloc[0] or exog.isna().iloc[-1]:
            raise ValueError(
                "The selected exogenous data does not cover the training period."
            )
        if exog.isna().any():
            exog = exog.interpolate(limit_direction="both")
        if exog.isna().any() or not np.isfinite(exog.to_numpy()).all():
            raise ValueError(
                "The selected exogenous data does not cover the training period."
            )
        exog_train = exog.to_frame()
        forecast_index = pd.date_range(
            monthly.index[-1] + pd.offsets.MonthBegin(),
            periods=forecast_horizon,
            freq="MS",
        )
        exog_forecast = pd.DataFrame(
            {"exogenous": exog.iloc[-1]},
            index=forecast_index,
        )

    model = sm.tsa.SARIMAX(
        monthly,
        exog=exog_train,
        order=(1, 1, 1),
        seasonal_order=(1, 1, 1, seasonal_period),
        enforce_stationarity=False,
        enforce_invertibility=False,
    )
    fitted = model.fit(disp=False, maxiter=100)
    predicted = fitted.get_forecast(
        steps=forecast_horizon,
        exog=exog_forecast,
    )
    forecast = predicted.predicted_mean.clip(0.0, 1.0)
    summary_frame = predicted.conf_int(alpha=0.05)
    summary_frame.columns = ["lower_95", "upper_95"]
    summary_frame["lower_95"] = summary_frame["lower_95"].clip(0.0, 1.0)
    summary_frame["upper_95"] = summary_frame["upper_95"].clip(0.0, 1.0)
    summary_frame["forecast"] = forecast
    return forecast, summary_frame.reset_index(names="date")


@st.cache_data(ttl="1d", max_entries=20)
def river_lag_reservoir_forecast(
    filling: pd.Series,
    history_months: int = 120,
    forecast_horizon: int = 12,
    lag_months: int = 12,
    exogenous: pd.Series | None = None,
) -> tuple[pd.Series, pd.DataFrame]:
    """Forecast reservoir filling with River's online linear regression.

    The lagged monthly filling values are streamed as independent features.
    This gives the assignment a lag-based alternative to the batch SARIMAX
    model and demonstrates incremental learning with the River framework.
    """
    if history_months < 24:
        raise ValueError("Use at least 24 months of history.")
    if not 1 <= forecast_horizon <= 36:
        raise ValueError("Forecast horizon must be between 1 and 36 months.")
    if lag_months < 1:
        raise ValueError("lag_months must be at least one.")

    monthly = (
        pd.Series(filling, name="filling")
        .astype(float)
        .resample("MS")
        .mean()
        .dropna()
        .tail(history_months)
    )
    monthly = monthly.loc[np.isfinite(monthly.to_numpy())]
    if len(monthly) < lag_months + 12:
        raise ValueError("The selected history is too short for lag-based forecasting.")

    exog_monthly = None
    if exogenous is not None:
        exog_monthly = (
            pd.Series(exogenous, name="exogenous")
            .astype(float)
            .resample("MS")
            .mean()
            .reindex(monthly.index)
        )
        if (
            exog_monthly.notna().sum() < 2
            or exog_monthly.isna().iloc[0]
            or exog_monthly.isna().iloc[-1]
        ):
            raise ValueError(
                "The selected exogenous data does not cover the training period."
            )
        if exog_monthly.isna().any():
            exog_monthly = exog_monthly.interpolate(limit_direction="both")
        if exog_monthly.isna().any():
            raise ValueError(
                "The selected exogenous data does not cover the training period."
            )
        if not np.isfinite(exog_monthly.to_numpy()).all():
            raise ValueError("The selected exogenous data contains invalid values.")

    model = preprocessing.StandardScaler() | linear_model.LinearRegression(
        intercept_lr=0.03,
    )
    residuals = []
    values = monthly.to_numpy(dtype=float)

    for index in range(lag_months, len(values)):
        features = {
            f"lag_{lag}": values[index - lag]
            for lag in range(1, lag_months + 1)
        }
        if exog_monthly is not None:
            features["exogenous"] = float(exog_monthly.iloc[index])
        prediction = model.predict_one(features)
        model.learn_one(features, values[index])
        residuals.append(values[index] - prediction)

    forecast_values = []
    lag_buffer = values[-lag_months:].tolist()
    forecast_index = pd.date_range(
        monthly.index[-1] + pd.offsets.MonthBegin(),
        periods=forecast_horizon,
        freq="MS",
    )
    future_exogenous = (
        float(exog_monthly.iloc[-1]) if exog_monthly is not None else None
    )
    for _ in forecast_index:
        features = {
            f"lag_{lag}": lag_buffer[-lag]
            for lag in range(1, lag_months + 1)
            if len(lag_buffer) >= lag
        }
        if future_exogenous is not None:
            features["exogenous"] = future_exogenous
        predicted_value = model.predict_one(features)
        if not pd.notna(predicted_value):
            predicted_value = float(monthly.iloc[-1])
        predicted_value = float(min(1.0, max(0.0, predicted_value)))
        forecast_values.append(predicted_value)
        lag_buffer.append(predicted_value)

    residual_std = float(pd.Series(residuals).std(ddof=1)) if len(residuals) > 1 else 0.0
    forecast = pd.Series(forecast_values, index=forecast_index, name="forecast")
    confidence = pd.DataFrame(
        {
            "date": forecast_index,
            "lower_95": (forecast - 1.96 * residual_std).clip(0.0, 1.0),
            "upper_95": (forecast + 1.96 * residual_std).clip(0.0, 1.0),
            "forecast": forecast,
        }
    )
    return forecast, confidence
