import streamlit as st

from core.database import initialize_database


st.set_page_config(
    page_title="Scalping Monitor",
    page_icon=":material/monitoring:",
    layout="wide",
)


@st.cache_resource
def ensure_database():
    initialize_database()


ensure_database()

page = st.navigation([
    st.Page("app_pages/live_terminal.py", title="Live Terminal (Watchlist & Buy List)", icon=":material/candlestick_chart:"),
    st.Page("app_pages/trade_stats.py", title="Trade Done & Statistik", icon=":material/analytics:"),
])
page.run()
