import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from scipy.fft import dct, idct
from scipy.signal import spectrogram
from sklearn.neighbors import LocalOutlierFactor
from statsmodels.tsa.seasonal import STL


def _numeric_series(
    data: pd.Series | pd.DataFrame,
    value_column: str,
) -> pd.Series:
    if isinstance(data, pd.DataFrame):
        if value_column not in data.columns:
            raise ValueError(f"Data is missing the {value_column!r} column.")
        if "time" in data.columns:
            series = pd.Series(
                data[value_column].to_numpy(),
                index=pd.to_datetime(data["time"], errors="raise"),
                name=value_column,
            )
        else:
            series = data[value_column].copy()
    elif isinstance(data, pd.Series):
        series = data.copy()
    else:
        raise TypeError("data must be a pandas Series or DataFrame.")

    values = pd.to_numeric(series, errors="raise").to_numpy(dtype=float)
    if len(values) < 3 or not np.isfinite(values).all():
        raise ValueError("The input must contain at least three finite observations.")
    series = pd.Series(values, index=series.index, name=value_column)
    return series


def align_weekly_weather_and_reservoir(
    weather: pd.DataFrame,
    reservoir: pd.Series,
    property_column: str,
    lag_weeks: int = 0,
) -> pd.DataFrame:
    """Align UTC weather and date-only reservoir observations by Norwegian week."""
    if property_column not in weather.columns:
        raise ValueError(f"Weather data is missing {property_column!r}.")
    if "time" not in weather.columns:
        raise ValueError("Weather data is missing the 'time' column.")
    if lag_weeks < 0:
        raise ValueError("lag_weeks must not be negative.")

    weather_times = pd.to_datetime(weather["time"], utc=True, errors="coerce")
    weather_times = weather_times.dt.tz_convert("Europe/Oslo").dt.tz_localize(None)
    weather_values = pd.to_numeric(weather[property_column], errors="coerce")
    valid_weather = weather_times.notna() & weather_values.notna()
    weather_series = pd.Series(
        weather_values.loc[valid_weather].to_numpy(),
        index=weather_times.loc[valid_weather],
        name="weather",
    )
    weather_series = weather_series.resample("W-SUN").mean()

    reservoir_series = pd.to_numeric(reservoir, errors="coerce")
    reservoir_index = pd.to_datetime(reservoir_series.index, errors="coerce")
    if isinstance(reservoir_index, pd.DatetimeIndex) and reservoir_index.tz is not None:
        reservoir_index = reservoir_index.tz_convert("Europe/Oslo").tz_localize(None)
    if isinstance(reservoir_index, pd.DatetimeIndex):
        valid_reservoir = ~reservoir_index.isna() & reservoir_series.notna().to_numpy()
        reservoir_series = reservoir_series.loc[valid_reservoir]
        reservoir_index = reservoir_index[valid_reservoir]
    reservoir_series.index = reservoir_index
    reservoir_series = reservoir_series.dropna().resample("W-SUN").mean()

    aligned = pd.concat(
        [
            weather_series,
            reservoir_series.shift(lag_weeks).rename("reservoir"),
        ],
        axis=1,
        sort=True,
    )
    return aligned.dropna()


def plot_precipitation_outliers(
    data: pd.DataFrame,
    frequency_cutoff: int = 52,
    n_standard_deviations: float = 3.0,
) -> tuple[plt.Figure, dict[str, float | int], pd.DataFrame]:
    """Plot precipitation with robust SPC limits estimated from high-pass DCT values."""
    series = _numeric_series(data, "precipitation")
    values = series.to_numpy()
    if not 1 <= frequency_cutoff < len(values):
        raise ValueError("frequency_cutoff must be between 1 and the series length.")
    if n_standard_deviations <= 0:
        raise ValueError("n_standard_deviations must be greater than zero.")

    coefficients = dct(values, type=2, norm="ortho")
    coefficients[:frequency_cutoff] = 0
    satv = idct(coefficients, type=2, norm="ortho")
    center = float(np.median(satv))
    robust_sigma = float(1.4826 * np.median(np.abs(satv - center)))
    if not np.isfinite(robust_sigma) or robust_sigma == 0:
        raise ValueError("Robust SATV variation is zero; SPC limits cannot be estimated.")

    seasonal_baseline = values - satv
    lower_limit = np.maximum(
        0,
        seasonal_baseline + center - n_standard_deviations * robust_sigma,
    )
    upper_limit = seasonal_baseline + center + n_standard_deviations * robust_sigma
    lower_outliers = satv < center - n_standard_deviations * robust_sigma
    upper_outliers = satv > center + n_standard_deviations * robust_sigma
    outlier_mask = lower_outliers | upper_outliers

    figure, axis = plt.subplots(figsize=(12, 5))
    axis.plot(series.index, values, color="#176B87", linewidth=1, label="Precipitation")
    axis.plot(
        series.index,
        lower_limit,
        color="#D97706",
        linestyle="--",
        linewidth=1,
        label="Robust SPC limits",
    )
    axis.plot(
        series.index,
        upper_limit,
        color="#D97706",
        linestyle="--",
        linewidth=1,
    )
    axis.scatter(
        series.index[outlier_mask],
        values[outlier_mask],
        color="#C1121F",
        s=18,
        label="Outlier",
        zorder=3,
    )
    axis.set(title="Hourly precipitation and robust SPC limits", ylabel="Precipitation (mm)")
    axis.legend()
    axis.grid(alpha=0.2)
    figure.tight_layout()

    outliers = pd.DataFrame(
        {
            "time": series.index[outlier_mask],
            "precipitation": values[outlier_mask],
            "lower_limit": lower_limit[outlier_mask],
            "upper_limit": upper_limit[outlier_mask],
            "direction": np.where(upper_outliers[outlier_mask], "high", "low"),
        }
    ).reset_index(drop=True)
    summary = {
        "observations": len(values),
        "outliers": int(outlier_mask.sum()),
        "outlier_percentage": float(100 * outlier_mask.mean()),
        "low_outliers": int(lower_outliers.sum()),
        "high_outliers": int(upper_outliers.sum()),
        "satv_median": center,
        "satv_robust_sigma": robust_sigma,
    }
    return figure, summary, outliers


def plot_temperature_anomalies(
    data: pd.DataFrame,
    contamination: float = 0.01,
) -> tuple[plt.Figure, dict[str, float | int], pd.DataFrame]:
    """Plot temperature and identify anomalies with Local Outlier Factor."""
    series = _numeric_series(data, "temperature_2m")
    values = series.to_numpy()
    if not 0 < contamination < 0.5:
        raise ValueError("contamination must be greater than zero and less than 0.5.")

    neighbors = min(20, len(values) - 1)
    detector = LocalOutlierFactor(
        n_neighbors=neighbors,
        contamination=contamination,
    )
    labels = detector.fit_predict(values.reshape(-1, 1))
    anomaly_mask = labels == -1

    figure, axis = plt.subplots(figsize=(12, 5))
    axis.plot(series.index, values, color="#176B87", linewidth=1, label="Temperature")
    axis.scatter(
        series.index[anomaly_mask],
        values[anomaly_mask],
        color="#C1121F",
        s=18,
        label="LOF anomaly",
        zorder=3,
    )
    axis.set(title="Hourly temperature anomalies (Local Outlier Factor)", ylabel="Temperature (Â°C)")
    axis.legend()
    axis.grid(alpha=0.2)
    figure.tight_layout()

    outliers = pd.DataFrame(
        {
            "time": series.index[anomaly_mask],
            "temperature_2m": values[anomaly_mask],
            "lof_score": detector.negative_outlier_factor_[anomaly_mask],
        }
    ).reset_index(drop=True)
    summary = {
        "observations": len(values),
        "anomalies": int(anomaly_mask.sum()),
        "anomaly_percentage": float(100 * anomaly_mask.mean()),
        "contamination": contamination,
    }
    return figure, summary, outliers


def plot_stl_decomposition(
    data: pd.Series | pd.DataFrame,
    period: int = 52,
    seasonal: int = 13,
    trend: int = 53,
    robust: bool = True,
) -> tuple[plt.Figure, object]:
    """Decompose a weekly reservoir-filling series with STL and plot its components."""
    series = _numeric_series(data, "fyllingsgrad")
    if period < 2:
        raise ValueError("period must be at least two.")
    if seasonal < 7 or seasonal % 2 == 0:
        raise ValueError("seasonal must be an odd integer of at least seven.")
    if trend <= period or trend % 2 == 0:
        raise ValueError("trend must be an odd integer greater than period.")
    if len(series) < 2 * period:
        raise ValueError(f"At least {2 * period} observations are required for STL.")

    decomposition = STL(
        series,
        period=period,
        seasonal=seasonal,
        trend=trend,
        robust=robust,
    ).fit()
    figure, axes = plt.subplots(4, 1, figsize=(12, 9), sharex=True)
    components = (
        (decomposition.observed, "Observed"),
        (decomposition.trend, "Trend"),
        (decomposition.seasonal, "Seasonal"),
        (decomposition.resid, "Residual"),
    )
    for axis, (values, label) in zip(axes, components):
        axis.plot(series.index, values, linewidth=1)
        axis.set_ylabel(label)
        axis.grid(alpha=0.2)
    axes[0].set_title("STL decomposition of reservoir filling")
    figure.tight_layout()
    return figure, decomposition


def plot_spectrogram(
    data: pd.Series | pd.DataFrame,
    window_length: int = 64,
    window_overlap: int = 32,
) -> plt.Figure:
    """Plot the spectrogram of a reservoir-filling series."""
    series = _numeric_series(data, "fyllingsgrad")
    if not 2 <= window_length <= len(series):
        raise ValueError("window_length must be between two and the series length.")
    if not 0 <= window_overlap < window_length:
        raise ValueError("window_overlap must be non-negative and less than window_length.")

    frequencies, times, power = spectrogram(
        series.to_numpy(),
        fs=1.0,
        window="hann",
        nperseg=window_length,
        noverlap=window_overlap,
        detrend="constant",
        scaling="density",
        mode="psd",
    )
    if isinstance(series.index, pd.DatetimeIndex) and len(series.index) > 1:
        interval = series.index.to_series().diff().median()
        time_axis = series.index[0] + pd.to_timedelta(
            times * interval.total_seconds(),
            unit="s",
        )
        x_label = "Date"
    else:
        time_axis = times
        x_label = "Samples from start"

    figure, axis = plt.subplots(figsize=(12, 5))
    mesh = axis.pcolormesh(
        time_axis,
        frequencies,
        10 * np.log10(power + np.finfo(float).tiny),
        shading="auto",
        cmap="magma",
    )
    figure.colorbar(mesh, ax=axis, label="Power spectral density (dB)")
    axis.set(
        title="Spectrogram of reservoir filling",
        xlabel=x_label,
        ylabel="Frequency (cycles per observation)",
    )
    figure.tight_layout()
    return figure


def plot_weather_satv_plotly(
    data: pd.DataFrame,
    value_column: str = "precipitation",
    property_name: str = "Precipitation",
    unit: str = "mm",
    frequency_cutoff: int = 52,
    n_standard_deviations: float = 3.0,
    clamp_lower_zero: bool = True,
) -> tuple[go.Figure, dict[str, float | int], pd.DataFrame]:
    """Create an interactive Plotly SATV/SPC chart for a weather property."""
    series = _numeric_series(data, value_column)
    values = series.to_numpy()
    if not 1 <= frequency_cutoff < len(values):
        raise ValueError("frequency_cutoff must be between 1 and the series length.")
    if n_standard_deviations <= 0:
        raise ValueError("n_standard_deviations must be greater than zero.")

    coefficients = dct(values, type=2, norm="ortho")
    coefficients[:frequency_cutoff] = 0
    satv = idct(coefficients, type=2, norm="ortho")
    center = float(np.median(satv))
    robust_sigma = float(1.4826 * np.median(np.abs(satv - center)))
    if not np.isfinite(robust_sigma) or robust_sigma == 0:
        raise ValueError("Robust SATV variation is zero; SPC limits cannot be estimated.")

    seasonal_baseline = values - satv
    lower_limit = seasonal_baseline + center - n_standard_deviations * robust_sigma
    if clamp_lower_zero:
        lower_limit = np.maximum(0, lower_limit)
    upper_limit = seasonal_baseline + center + n_standard_deviations * robust_sigma
    lower_outliers = satv < center - n_standard_deviations * robust_sigma
    upper_outliers = satv > center + n_standard_deviations * robust_sigma
    outlier_mask = lower_outliers | upper_outliers

    outliers = pd.DataFrame(
        {
            "time": series.index[outlier_mask],
            value_column: values[outlier_mask],
            "lower_limit": lower_limit[outlier_mask],
            "upper_limit": upper_limit[outlier_mask],
            "direction": np.where(upper_outliers[outlier_mask], "high", "low"),
        }
    ).reset_index(drop=True)
    summary = {
        "observations": len(values),
        "outliers": int(outlier_mask.sum()),
        "outlier_percentage": float(100 * outlier_mask.mean()),
        "low_outliers": int(lower_outliers.sum()),
        "high_outliers": int(upper_outliers.sum()),
        "satv_median": center,
        "satv_robust_sigma": robust_sigma,
    }

    figure = go.Figure()
    figure.add_trace(go.Scatter(
        x=series.index,
        y=values,
        mode="lines",
        name=property_name,
        line={"color": "#025C4F"},
    ))
    figure.add_trace(go.Scatter(
        x=series.index,
        y=upper_limit,
        mode="lines",
        name="Upper SPC limit",
        line={"color": "#DB003A", "dash": "dash"},
    ))
    figure.add_trace(go.Scatter(
        x=series.index,
        y=lower_limit,
        mode="lines",
        name="Lower SPC limit",
        line={"color": "#DB003A", "dash": "dash"},
    ))
    if not outliers.empty:
        figure.add_trace(go.Scatter(
            x=outliers["time"],
            y=outliers[value_column],
            mode="markers",
            name="Outlier",
            marker={"color": "#FFD757", "size": 8},
        ))
    figure.update_layout(
        title=f"Hourly {property_name.lower()} and robust SPC limits",
        xaxis_title="Time",
        yaxis_title=f"{property_name} ({unit})",
        hovermode="x unified",
    )
    return figure, summary, outliers


def plot_precipitation_outliers_plotly(
    data: pd.DataFrame,
    frequency_cutoff: int = 52,
    n_standard_deviations: float = 3.0,
) -> tuple[go.Figure, dict[str, float | int], pd.DataFrame]:
    """Create an interactive Plotly version of precipitation SPC analysis."""
    return plot_weather_satv_plotly(
        data,
        value_column="precipitation",
        property_name="Precipitation",
        unit="mm",
        frequency_cutoff=frequency_cutoff,
        n_standard_deviations=n_standard_deviations,
        clamp_lower_zero=True,
    )


def plot_temperature_anomalies_plotly(
    data: pd.DataFrame,
    contamination: float = 0.01,
) -> tuple[go.Figure, dict[str, float | int], pd.DataFrame]:
    """Create an interactive Plotly version of temperature LOF analysis."""
    return plot_weather_anomalies_plotly(
        data,
        value_column="temperature_2m",
        property_name="Temperature",
        unit="deg C",
        contamination=contamination,
    )


def plot_weather_anomalies_plotly(
    data: pd.DataFrame,
    value_column: str,
    property_name: str,
    unit: str,
    contamination: float = 0.01,
) -> tuple[go.Figure, dict[str, float | int], pd.DataFrame]:
    """Run LOF on a selected weather property and return a Plotly chart."""
    series = _numeric_series(data, value_column)
    if not 0 < contamination < 0.5:
        raise ValueError("contamination must be greater than zero and less than 0.5.")

    detector = LocalOutlierFactor(
        n_neighbors=min(20, len(series) - 1),
        contamination=contamination,
    )
    anomaly_mask = detector.fit_predict(series.to_numpy().reshape(-1, 1)) == -1
    anomalies = pd.DataFrame(
        {
            "time": series.index[anomaly_mask],
            value_column: series.to_numpy()[anomaly_mask],
            "lof_score": detector.negative_outlier_factor_[anomaly_mask],
        }
    ).reset_index(drop=True)
    summary = {
        "observations": len(series),
        "anomalies": int(anomaly_mask.sum()),
        "anomaly_percentage": float(100 * anomaly_mask.mean()),
        "contamination": contamination,
    }

    figure = go.Figure()
    figure.add_trace(go.Scatter(
        x=series.index,
        y=series.to_numpy(),
        mode="lines",
        name=property_name,
        line={"color": "#025C4F"},
    ))
    if not anomalies.empty:
        figure.add_trace(go.Scatter(
            x=anomalies["time"],
            y=anomalies[value_column],
            mode="markers",
            name="LOF anomaly",
            marker={"color": "#DB003A", "size": 9},
        ))
    figure.update_layout(
        title=f"Hourly {property_name.lower()} anomalies using Local Outlier Factor",
        xaxis_title="Time",
        yaxis_title=f"{property_name} ({unit})",
        hovermode="x unified",
    )
    return figure, summary, anomalies


def plot_stl_decomposition_plotly(
    data: pd.Series | pd.DataFrame,
    period: int = 52,
    seasonal: int = 13,
    trend: int = 53,
    robust: bool = True,
) -> tuple[go.Figure, object]:
    """Create an interactive four-panel Plotly STL decomposition."""
    _, decomposition = plot_stl_decomposition(
        data,
        period,
        seasonal,
        trend,
        robust,
    )
    components = (
        ("Observed", decomposition.observed),
        ("Trend", decomposition.trend),
        ("Seasonal", decomposition.seasonal),
        ("Residual", decomposition.resid),
    )
    figure = make_subplots(
        rows=4,
        cols=1,
        shared_xaxes=True,
        subplot_titles=[label for label, _ in components],
    )
    for row, (label, values) in enumerate(components, start=1):
        figure.add_trace(go.Scatter(
            x=values.index,
            y=values,
            mode="lines",
            name=label,
            line={"color": "#025C4F"},
        ), row=row, col=1)
    figure.update_layout(
        title="STL decomposition of reservoir filling",
        height=700,
        showlegend=False,
    )
    return figure, decomposition


def plot_spectrogram_plotly(
    data: pd.Series | pd.DataFrame,
    window_length: int = 64,
    window_overlap: int = 32,
) -> go.Figure:
    """Create an interactive Plotly spectrogram."""
    series = _numeric_series(data, "fyllingsgrad")
    frequencies, times, power = spectrogram(
        series.to_numpy(),
        fs=1.0,
        window="hann",
        nperseg=window_length,
        noverlap=window_overlap,
        detrend="constant",
        scaling="density",
        mode="psd",
    )
    if isinstance(series.index, pd.DatetimeIndex) and len(series.index) > 1:
        interval = series.index.to_series().diff().median()
        time_axis = series.index[0] + pd.to_timedelta(
            times * interval.total_seconds(),
            unit="s",
        )
        x_title = "Date"
    else:
        time_axis = times
        x_title = "Samples from start"

    figure = go.Figure(go.Heatmap(
        x=time_axis,
        y=frequencies,
        z=10 * np.log10(power + np.finfo(float).tiny),
        colorscale="Viridis",
        colorbar={"title": "Power (dB)"},
    ))
    figure.update_layout(
        title="Spectrogram of reservoir filling",
        xaxis_title=x_title,
        yaxis_title="Frequency (cycles per observation)",
        height=500,
    )
    return figure
