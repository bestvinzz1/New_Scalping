import streamlit as st

from core.database import DATABASE_FILE, initialize_database


st.set_page_config(
    page_title="Scalping Monitor",
    page_icon=":material/monitoring:",
    layout="wide",
)


@st.cache_resource
def ensure_database():
    initialize_database()
    return str(DATABASE_FILE)


database_path = ensure_database()
st.sidebar.caption(f"Database: {database_path}")
st.sidebar.caption("Dashboard ini membaca database scanner lokal.")

page = st.navigation([
    st.Page("app_pages/monitor.py", title="Monitor live", icon=":material/monitoring:"),
    st.Page("app_pages/technical.py", title="Level teknikal", icon=":material/analytics:"),
    st.Page("app_pages/performance.py", title="Performa dan riwayat", icon=":material/query_stats:"),
    st.Page("app_pages/backtest.py", title="Backtest aturan", icon=":material/science:"),
])
page.run()
