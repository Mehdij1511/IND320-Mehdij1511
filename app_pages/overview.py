import streamlit as st


st.title("Portfolio overview")
st.write(
    "Explore Norwegian reservoir data, weather observations, and electricity flows "
    "through the analysis-based navigation in the sidebar."
)

top_left, top_right = st.columns(2)
bottom_left, bottom_right = st.columns(2)

with top_left:
    with st.container(border=True):
        st.caption("NVE")
        st.markdown("**Reservoir data**")

with top_right:
    with st.container(border=True):
        st.caption("Open-Meteo")
        st.markdown("**ERA5 weather**")

with bottom_left:
    with st.container(border=True):
        st.caption("ENTSO-E")
        st.markdown("**Physical flows**")

with bottom_right:
    with st.container(border=True):
        st.caption("MongoDB")
        st.markdown("**Processed flows**")

st.subheader("Application structure")
st.markdown(
    """
    - **Reservoirs:** NVE table, interactive plot, snapshot, seasonality, area map, and SARIMAX/River forecast.
    - **Weather:** Open-Meteo/ERA5 SATV/SPC and LOF outliers, plus sliding-window correlation with reservoir filling.
    - **Electricity flows:** Live ENTSO-E physical flows and Spark/MongoDB monthly summaries.
    - **Currency:** Norges Bank EUR/NOK and USD/NOK exchange rates.
    - **Data sources:** APIs, databases, caching, and processing lineage.
    """
)