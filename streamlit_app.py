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
    st.Page("app_pages/monitor.py", title="Monitor live", icon=":material/monitoring:"),
    st.Page("app_pages/technical.py", title="Level teknikal", icon=":material/analytics:"),
    st.Page("app_pages/trading_sizing.py", title="Robo Trading & Position Sizing", icon=":material/precision_manufacturing:"),
    st.Page("app_pages/performance.py", title="Performa dan riwayat", icon=":material/query_stats:"),
    st.Page("app_pages/backtest.py", title="Backtest aturan", icon=":material/science:"),
    st.Page("app_pages/market_database.py", title="Database Screener & Fundamental", icon=":material/database:"),
    st.Page("app_pages/scalpingmonitor_v3.py", title="Robo Trading & Position Sizing V3", icon=":material/monitoring:"),
])
page.run()
