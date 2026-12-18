"""
app.py
------
ASGI entry point for production hosting (Vercel). It serves the Streamlit
app in ``streamlit_app.py`` through Streamlit's own Starlette server
(``st.App``), so any ASGI server can run it:

    uvicorn app:app --port 8501

For local development with reload-on-save, run the script directly:

    streamlit run streamlit_app.py
"""

from pathlib import Path

from streamlit import config
from streamlit.starlette import App

# Production server: no reload-on-save file watching (on Vercel it would
# also crawl the vendored packages, which sit inside the app folder).
# Set in code because only `streamlit run` reads STREAMLIT_* env vars.
config.set_option("server.fileWatcherType", "none")

app = App(Path(__file__).with_name("streamlit_app.py"))
