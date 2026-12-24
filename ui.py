"""
ui.py
-----
DSE Terminal — multi-stock monitoring platform (Version 2).

The site itself, served by app.py. Sets up the page, the global premium
theme, the shared sidebar control panel, and the multi-view navigation. The heavy lifting
(scraping the whole market, storing history, evaluating alerts, sending
WhatsApp notifications) runs in a background thread owned by the
process-wide ``MarketMonitor`` singleton (see runtime.get_monitor).
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="DSE Terminal — Live Market Monitor",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="auto",  # closed on phones, where it covers the page
)

from components import styles  # noqa: E402
from runtime import (background, get_monitor, load_user,  # noqa: E402
                     render_flash, render_sidebar)
from utils import setup_logging  # noqa: E402

setup_logging()

monitor = get_monitor()  # starts loading the market

# ---- Multi-view navigation (modern st.navigation API) ----
# Before load_user, which can end the run: the browser would else forget
# which page the visitor's link was for.
overview = st.Page("views/overview.py", title="Market Overview",
                   icon=":material/dashboard:")
dashboard = st.Page("views/dashboard.py", title="My Dashboard",
                    icon=":material/grid_view:", default=True)
details = st.Page("views/details.py", title="Stock Details",
                  icon=":material/insights:")
watchlists = st.Page("views/watchlists.py", title="Watchlists",
                     icon=":material/star:")
bulk_download = st.Page("views/bulk_download.py", title="Bulk Download",
                        icon=":material/download:")
settings = st.Page("views/settings.py", title="Settings",
                   icon=":material/settings:")

nav = st.navigation([dashboard, overview, details, watchlists,
                     bulk_download, settings])

user = load_user()
styles.inject(user.theme)

# First paint: make sure the market cache is populated so every view has
# data to show. Cheap on subsequent runs (returns immediately when ready).
if not monitor.market_ready():
    with st.spinner("Loading the Dhaka Stock Exchange market…"):
        monitor.ensure_loaded()

# Shared chrome rendered under the navigation on every view.
render_sidebar(monitor)


@st.fragment(run_every="5s")
def wait_for_dse() -> None:
    if monitor.market_ready():
        st.rerun()
    st.warning("The Dhaka Stock Exchange's website doesn't answer at the "
               "moment. This page keeps trying.", icon="📡")


if monitor.market_ready():
    nav.run()
else:
    wait_for_dse()

st.markdown('<p class="site-note">Unofficial site, not run by the Dhaka Stock '
            'Exchange. For information only, not investment advice.</p>',
            unsafe_allow_html=True)

# Top-toast notifications (slide down, hold ~1.5s, slide up). Rendered last
# so actions that don't trigger a rerun still surface their toast this pass.
render_flash()
background()
