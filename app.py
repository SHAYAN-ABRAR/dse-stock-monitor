"""
app.py
------
What Vercel runs: an ASGI app that serves the site in ``ui.py``. The pages
are drawn with the Streamlit library; everything that library needs to run
well on Vercel is set up here. The same app runs locally with:

    uvicorn app:app --port 8501
"""

import asyncio
import os
import time
from pathlib import Path

import streamlit
from starlette.middleware import Middleware
from starlette.responses import FileResponse, HTMLResponse
from starlette.routing import Route
from streamlit import config
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.starlette import App

from user_data import STORAGE_KEY

# Vercel's Hobby plan ends any connection 300 s after it opened, and does so
# by destroying the server: every visitor's session, running downloads and
# collected prices are lost. RecycleWebSocket closes each page's connection
# itself before that; the browser is back in its session within a second.
# It waits until the page is idle: closing during a page update loses part
# of it, and that can blank the whole page (Streamlit's frontend crashes).
RECYCLE = {240.0: 5.0,   # {seconds since it opened: seconds the page has to
           270.0: 0.3}   #  have been idle to close it from then on}
RECYCLE_BY = 290.0       # close it now, idle or not


class RecycleWebSocket:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "websocket":
            await self.app(scope, receive, send)
            return
        opened = idle_since = time.monotonic()
        incoming = None
        due = False

        async def receive_until_due():
            nonlocal incoming, idle_since, due
            incoming = incoming or asyncio.ensure_future(receive())
            while not due:
                done, _ = await asyncio.wait([incoming], timeout=0.2)
                now = time.monotonic()
                due = now - opened >= RECYCLE_BY
                if done:
                    message, incoming = incoming.result(), None
                    idle_since = float("inf")  # a page update starts now
                    return message
                due = due or any(now - opened >= age and now - idle_since >= idle
                                 for age, idle in RECYCLE.items())
            incoming.cancel()
            return {"type": "websocket.disconnect", "code": 1001}

        async def watched_send(message):
            nonlocal idle_since
            await send(message)
            data = message.get("bytes") or b""
            if len(data) < 200:  # the status message is tiny: skip the rest
                msg = ForwardMsg.FromString(data)
                if msg.WhichOneof("type") == "session_status_changed":
                    # Streamlit sends it first and last in every page update.
                    running = msg.session_status_changed.script_is_running
                    idle_since = float("inf") if running else time.monotonic()

        # Streamlit must see the disconnect (and set the session aside)
        # before the browser does: a browser that is back too early finds
        # its session taken and is given an empty new one.
        await self.app(scope, receive_until_due, watched_send)
        if due:
            await send({"type": "websocket.close", "code": 1001})


# Settings, passed the way the library's command line would: in one go and
# before it first reads them.
config.get_config_options(force_reparse=True, options_from_flags={
    # Vercel installs packages under _vendor/ instead of site-packages, which
    # Streamlit takes for a source checkout: every page would be a 404.
    "global.developmentMode": False,
    # Reload on save is for local work. On Vercel it would also crawl the
    # installed packages, which sit inside the app folder.
    "server.fileWatcherType": "none" if os.getenv("VERCEL") else "auto",
    "client.toolbarMode": "minimal",    # no "Made with Streamlit" menu
    "browser.gatherUsageStats": False,  # visitors' browsers would send it
    # A fixed base under the app's own dark/light switch. Without it, menus
    # and inputs follow the visitor's system colours instead of the switch.
    "theme.base": "dark",
    "theme.primaryColor": "#7c3aed",
    "theme.backgroundColor": "#0b1322",
    "theme.secondaryBackgroundColor": "#0f1830",
    "theme.textColor": "#e8eefc",
    "theme.font": "sans serif",
})

# The page as sent before the app has loaded: link previews show its title,
# description and picture, visitors see its loading screen until the app's
# first page is complete (components/device.py removes it then).
TITLE = "DSE Terminal — Live Market Monitor"
ABOUT = ("Live prices, charts and price alerts for every stock on the Dhaka "
         "Stock Exchange. Unofficial, for information only.")
HEAD = f"""<title>{TITLE}</title>
    <meta name="description" content="{ABOUT}">
    <meta property="og:type" content="website">
    <meta property="og:title" content="{TITLE}">
    <meta property="og:description" content="{ABOUT}">
    <meta property="og:image" content="https://dse-stock-monitor.vercel.app/preview.jpg">
    <meta property="og:image:width" content="1200">
    <meta property="og:image:height" content="630">
    <meta name="twitter:card" content="summary_large_image">
    <style>
      #boot {{
        position: fixed; inset: 0; z-index: 999999; display: grid;
        place-content: center; justify-items: center; gap: 14px;
        font: 600 1rem "Inter", "Segoe UI", system-ui, sans-serif;
        color: #46546f; background: #f2f6fc;
        animation: boot-over 0s 60s forwards; /* in case the app fails */
      }}
      #boot.dark {{ color: #b3c3e2; background: #0b1322; }}
      #boot b {{ font-size: 1.6rem; color: #18253e; }}
      #boot.dark b {{ color: #fff; }}
      #boot i {{ width: 190px; height: 4px; border-radius: 4px;
                background: #7c3aed; animation: boot-wait 1s infinite alternate; }}
      @keyframes boot-wait {{ from {{ transform: scaleX(.15); }} }}
      @keyframes boot-over {{ to {{ visibility: hidden; }} }}
    </style>"""
BOOT = f"""<body>
    <div id="boot" role="status">
      <b>📈 DSE Terminal</b><i></i>Loading the stock market…
    </div>
    <script>
      try {{
        if (JSON.parse(localStorage.getItem("{STORAGE_KEY}")).theme === "dark")
          document.getElementById("boot").className = "dark";
      }} catch {{}} // nothing saved yet, or not allowed to look
    </script>"""
INDEX = (Path(streamlit.__file__).parent / "static" / "index.html").read_text(
    encoding="utf-8")
for theirs, ours in {
    "<title>Streamlit</title>": HEAD,
    "./favicon.png":
        "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' "
        "viewBox='0 0 100 100'><text y='.9em' font-size='90'>📈</text></svg>",
    "<body>": BOOT,
}.items():
    INDEX = INDEX.replace(theirs, ours)


UI = Path(__file__).with_name("ui.py")


async def index(request):
    return HTMLResponse(INDEX, headers={"Cache-Control": "no-cache"})


async def preview(request):
    return FileResponse(UI.with_name("preview.jpg"))


app = App(UI, middleware=[Middleware(RecycleWebSocket)],
          routes=[Route("/preview.jpg", preview), Route("/", index)] + [
              Route(f"/{page.stem}", index)
              for page in UI.with_name("views").glob("*.py")])
