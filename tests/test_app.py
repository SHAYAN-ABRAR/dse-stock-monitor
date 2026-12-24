"""
tests/test_app.py
-----------------
What a browser, or WhatsApp making a link preview, gets before the app has
loaded. It is Streamlit's own page with parts replaced, which a new Streamlit
version could undo without any error. No network.

    python -m unittest discover tests
"""

import asyncio
import re
import struct
import sys
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from streamlit import config

sys.path.insert(0, str(Path(__file__).parent.parent))
import app  # noqa: E402
from user_data import STORAGE_KEY  # noqa: E402


def get(path: str) -> tuple:
    """(content type, body) of a page of the site."""
    sent = []

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    asyncio.run(app.app({"type": "http", "method": "GET", "path": path,
                         "root_path": "", "query_string": b"", "headers": []},
                        receive, send))
    return (dict(sent[0]["headers"])[b"content-type"].decode(),
            b"".join(message.get("body", b"") for message in sent[1:]))


class FirstPage(unittest.TestCase):
    def setUp(self):
        self.html = get("/details")[1].decode()

    def meta(self, name):
        found = re.search(rf'<meta (?:name|property)="{name}" content="([^"]+)"',
                          self.html)
        self.assertIsNotNone(found, f"no {name}")
        return found[1]

    def test_link_preview_has_title_and_description(self):
        self.assertIn("<title>DSE Terminal", self.html)
        self.assertNotIn("favicon.png", self.html)
        self.assertIn("DSE Terminal", self.meta("og:title"))
        self.assertIn("Dhaka Stock Exchange", self.meta("og:description"))
        self.assertIn("Dhaka Stock Exchange", self.meta("description"))

    def test_link_preview_has_a_picture_whatsapp_accepts(self):
        url = urlsplit(self.meta("og:image"))
        self.assertEqual(url.scheme, "https")  # it needs the full address
        kind, picture = get(url.path)
        self.assertEqual(kind, "image/jpeg")
        self.assertLess(len(picture), 300_000)
        size = re.search(rb"\xff[\xc0\xc2]..\x08(....)", picture, re.S)
        self.assertEqual(struct.unpack(">HH", size[1]), (630, 1200))

    def test_loading_screen_is_drawn_first_and_in_the_saved_theme(self):
        boot = self.html.index('<div id="boot"')
        self.assertLess(self.html.index("<body>"), boot)
        self.assertLess(boot, self.html.index('<div id="root"'))
        self.assertIn(f'localStorage.getItem("{STORAGE_KEY}")', self.html)

    def test_no_usage_data_goes_to_streamlit(self):
        self.assertFalse(config.get_option("browser.gatherUsageStats"))


if __name__ == "__main__":
    unittest.main()
