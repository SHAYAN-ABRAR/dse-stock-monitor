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
from starlette.responses import HTMLResponse
from starlette.routing import Route
from streamlit import config
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.starlette import App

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
    # A fixed base under the app's own dark/light switch. Without it, menus
    # and inputs follow the visitor's system colours instead of the switch.
    "theme.base": "dark",
    "theme.primaryColor": "#7c3aed",
    "theme.backgroundColor": "#0b1322",
    "theme.secondaryBackgroundColor": "#0f1830",
    "theme.textColor": "#e8eefc",
    "theme.font": "sans serif",
})

# The page as sent before the app has loaded: its title and icon are what
# the browser tab shows meanwhile, and what link previews show for good.
INDEX = (Path(streamlit.__file__).parent / "static" / "index.html").read_text(
    encoding="utf-8")
for theirs, ours in {
    "<title>Streamlit</title>":
        "<title>DSE Terminal — Live Market Monitor</title>",
    "./favicon.png":
        "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' "
        "viewBox='0 0 100 100'><text y='.9em' font-size='90'>📈</text></svg>",
}.items():
    INDEX = INDEX.replace(theirs, ours)


async def index(request):
    return HTMLResponse(INDEX, headers={"Cache-Control": "no-cache"})


UI = Path(__file__).with_name("ui.py")
app = App(UI, middleware=[Middleware(RecycleWebSocket)],
          routes=[Route("/", index)] + [
              Route(f"/{page.stem}", index)
              for page in UI.with_name("views").glob("*.py")])
