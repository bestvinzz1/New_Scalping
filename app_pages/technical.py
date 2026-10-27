import streamlit as st

from services.dashboard_data import load_current_positions
from services.position_metrics import TECHNICAL_TABLE_COLUMNS


@st.cache_data(ttl=5, max_entries=4)
def current_positions():
    return load_current_positions()


st.title("Level teknikal")
st.caption(
    "Pantau ATR(14), support, resistance, dan jarak harga dalam satuan ATR "
    "untuk seluruh posisi aktif."
)


@st.fragment(run_every="5s")
def technical_monitor():
    positions, state_updated_at = current_positions()
    available = [column for column in TECHNICAL_TABLE_COLUMNS if column in positions.columns]

    if positions.empty:
        st.info("Belum ada posisi aktif untuk dipantau.")
        return

    technical = positions.loc[:, available].copy()
    st.dataframe(
        technical,
        hide_index=True,
        height=800,
        width="stretch",
        key="technical_levels_table_v4",
    )

    st.caption(
        "ATR(14) menggunakan timeframe harian AFL. AFL menyimpan ATR sebagai "
        "persentase; nilai ATR absolut diturunkan dari persentase tersebut dan Last Price. "
        "ATR saat entry tidak tersedia, sehingga Move Since Entry memakai ATR terkini."
    )
    if state_updated_at:
        st.caption(f"State terakhir disimpan: {state_updated_at}")


technical_monitor()
