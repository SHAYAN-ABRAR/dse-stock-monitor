"""
tests/test_bulk_download.py
---------------------------
What keeps a bulk download alive: retrying DSE's cut-off pages, building in
the background, and closing connections before Vercel does. No network.

    python -m unittest discover tests
"""

import asyncio
import logging
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

sys.path.insert(0, str(Path(__file__).parent.parent))
import app  # noqa: E402
import company  # noqa: E402

logging.disable(logging.CRITICAL)  # the failures below are on purpose
PAGE = "x" * 600 + "</html>"


def _response(text, status=200):
    resp = requests.Response()
    resp.status_code, resp._content = status, text.encode()
    return resp


class Get(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("company.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_cut_off_page_is_fetched_again(self):
        answers = [_response("x" * 600), _response(PAGE)]
        with mock.patch("company.requests.get", side_effect=answers):
            self.assertEqual(company._get("http://dse/"), PAGE)
        self.assertEqual(self.sleep.call_count, 1)

    def test_refusal_is_not_retried(self):
        with mock.patch("company.requests.get",
                        return_value=_response(PAGE, 403)) as get:
            self.assertRaises(company.CompanyFetchError,
                              company._get, "http://dse/")
        self.assertEqual(get.call_count, 1)

    def report_when_graphs_answer(self, answer):
        def get(url, **_):
            return _response(PAGE) if url == company.COMPANY_URL else answer

        with mock.patch("company.requests.get", side_effect=get), \
             mock.patch("company._parse_company_page",
                        return_value=("Name", ["tables"])):
            return company.fetch_company_report("S1")

    def test_report_is_not_passed_off_as_complete_without_its_graphs(self):
        with self.assertRaises(company.CompanyFetchError):
            self.report_when_graphs_answer(_response("x" * 600))

    def test_report_survives_dse_dropping_the_graph_pages(self):
        report = self.report_when_graphs_answer(_response("", 410))
        self.assertEqual([g.points for g in report.graphs], [[], [], []])


class Bulk(unittest.TestCase):
    CODES = [f"S{n}" for n in range(200)]

    def run_job(self, fetch, act=lambda job: None):
        """Run a BulkJob on 200 stocks; returns it and the codes it tried."""
        tried = []

        def counted(code):
            tried.append(code)
            return fetch(code)

        with mock.patch("company.get_company_report", counted):
            job = company.BulkJob(self.CODES, lambda reports, failures: b"file")
            act(job)
            give_up_at = time.monotonic() + 10
            while not job.finished and time.monotonic() < give_up_at:
                time.sleep(0.01)
        self.assertTrue(job.finished)
        return job, tried

    def test_one_failure_does_not_spoil_the_file(self):
        def fetch(code):
            if code == "S7":
                raise company.CompanyFetchError("cut off")
            return SimpleNamespace(code=code)

        job, _ = self.run_job(fetch)
        self.assertEqual((job.data, job.error, job.done), (b"file", "", 200))
        self.assertEqual(job.fetched, [c for c in self.CODES if c != "S7"])
        self.assertEqual(job.failures, [("S7", "cut off")])

    def test_stops_early_when_dse_is_down(self):
        def fetch(code):
            time.sleep(0.02)
            raise company.CompanyFetchError("DSE is down")

        job, tried = self.run_job(fetch)
        self.assertEqual((job.data, job.error), (b"", "DSE is down"))
        self.assertLess(len(tried), 100)

    def test_cancel(self):
        def fetch(code):
            time.sleep(0.02)
            return SimpleNamespace(code=code)

        job, tried = self.run_job(fetch, act=lambda job: job.cancel())
        self.assertEqual((job.data, job.error), (b"", "cancelled"))
        self.assertLess(len(tried), 100)


class Recycle(unittest.TestCase):
    def connect(self, updates, recycle, recycle_by):
        """One connection: a click, then a page update that takes 0.4 s per
        piece. Returns what happened, in order."""
        log = []

        async def browser_sends():
            if log:
                await asyncio.Event().wait()  # nothing more
            log.append("click")
            return {"type": "websocket.receive"}

        async def browser_gets(message):
            log.append(message.get("note", message["type"]))

        async def streamlit(scope, receive, send):
            async def update_page():
                for n in range(updates):
                    await asyncio.sleep(0.4)
                    await send({"type": "websocket.send", "bytes": b"",
                                "note": n})
                done = ForwardMsg()
                done.session_status_changed.script_is_running = False
                await send({"type": "websocket.send", "note": "up to date",
                            "bytes": done.SerializeToString()})

            await receive()
            task = asyncio.ensure_future(update_page())
            log.append((await receive())["type"])
            task.cancel()

        with mock.patch.multiple(app, RECYCLE=recycle, RECYCLE_BY=recycle_by):
            asyncio.run(asyncio.wait_for(
                app.RecycleWebSocket(streamlit)(
                    {"type": "websocket"}, browser_sends, browser_gets), 10))
        return log

    def test_waits_for_the_page_update_to_arrive(self):
        # Closing halfway through one blanked the whole page. Streamlit has
        # to see the disconnect first, or the browser gets a new session.
        self.assertEqual(
            self.connect(updates=3, recycle={0: 0.3}, recycle_by=60),
            ["click", 0, 1, 2, "up to date",
             "websocket.disconnect", "websocket.close"])

    def test_closes_in_time_even_if_never_idle(self):
        started = time.monotonic()
        log = self.connect(updates=99, recycle={0: 0.3}, recycle_by=1)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(log[-2:], ["websocket.disconnect", "websocket.close"])


class Page(unittest.TestCase):
    def test_library_branding_is_replaced(self):
        # Plain text replacements: a library update could make them miss.
        self.assertIn("<title>DSE Terminal", app.INDEX)
        self.assertNotIn("<title>Streamlit", app.INDEX)
        self.assertNotIn("favicon.png", app.INDEX)

    def test_images_are_served(self):
        # Starlette 1.8+ drops the start of every image Streamlit 1.58 sends.
        sent = []

        async def receive():
            await asyncio.Event().wait()  # the browser just waits

        async def send(message):
            sent.append(message)

        asyncio.run(asyncio.wait_for(app.app(
            {"type": "http", "method": "GET", "path": "/favicon.png",
             "root_path": "", "query_string": b"", "headers": []},
            receive, send), 10))
        self.assertEqual(sent[0].get("status"), 200)


if __name__ == "__main__":
    unittest.main()
