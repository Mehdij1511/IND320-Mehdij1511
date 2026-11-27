from datetime import date

import plotly.express as px
import requests
import streamlit as st

from utils.part4_data import download_norges_bank_rates
from utils.plot_theme import style_nmbu_figure


# This page is a small, interactive wrapper around the reproducible notebook
# currency download function. It validates selections before making an API call.
st.title("Currency exchange rates")
st.write("Download daily EUR and USD exchange rates against Norwegian krone.")

# Keep currency selection and date selection together, as they define the
# exact subset sent to the Norges Bank download function.
left, right = st.columns(2)
with left:
    currencies = st.pills(
        "Currencies",
        options=["EUR", "USD"],
        default=["EUR", "USD"],
        selection_mode="multi",
    )
with right:
    period = st.date_input(
        "Date range",
        value=(date(2024, 1, 1), date(2024, 12, 31)),
    )

if not currencies:
    st.info("Select at least one currency.")
elif not isinstance(period, tuple) or len(period) != 2:
    st.info("Select both a start and end date.")
else:
    start_date, end_date = period
    try:
        # The cached download is shown while the data request is running.
        with st.spinner("Downloading exchange rates from Norges Bank..."):
            rates = download_norges_bank_rates(start_date, end_date, currencies)
    except (requests.RequestException, RuntimeError, ValueError) as error:
        st.error(f"Could not download Norges Bank exchange rates: {error}")
    else:
        # Plotly is used instead of a static chart so the date range and
        # individual observations remain interactive.
        figure = px.line(
            rates,
            x="date",
            y="rate_nok",
            color="currency",
            markers=True,
            labels={"date": "Date", "rate_nok": "NOK per currency unit", "currency": "Currency"},
            title="Norges Bank exchange rates",
        )
        style_nmbu_figure(figure, height=500)
        st.plotly_chart(figure, width="stretch")
        st.dataframe(rates, hide_index=True, width="stretch")
