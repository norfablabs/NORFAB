import asyncio
import gc
import json
import re
import socket
import tempfile
from pathlib import Path

from tornado.httpclient import HTTPRequest
from tornado.testing import AsyncHTTPTestCase, gen_test
from tornado.web import Application
from tornado.websocket import WebSocketClientConnection, websocket_connect

from norfab.clients.nfweb.terminal import TerminalApplication
from norfab.core.nfapi import NorFab


class TestNFWebTerminal(AsyncHTTPTestCase):
    def get_app(self) -> Application:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            endpoint = f"tcp://127.0.0.1:{port.getsockname()[1]}"
        self.inventory = Path(folder.name) / "inventory.yaml"
        self.inventory.write_text(
            f"broker:\n  endpoint: {endpoint}\n  zmq_auth: false\n"
            "topology:\n  broker: true\n  workers: []\nworkers: {}\n",
            encoding="utf-8",
        )
        self.terminal = TerminalApplication(str(self.inventory), folder.name, endpoint)
        self.url = "/api/v1/terminal/session"
        return Application(self.terminal.routes())

    async def read_until(self, ws: WebSocketClientConnection, expected: str) -> None:
        output = ""
        while expected not in re.sub(r"\x1b\[[0-9;]*m", "", output):
            chunk = await ws.read_message()
            assert chunk is not None, output
            output += chunk
            if "\x1b[6n" in chunk:
                await ws.write_message("\x1b[1;1R")
            if "\x1b[c" in chunk:
                await ws.write_message("\x1b[?1;2c")

    @gen_test
    async def test_https_origin_cannot_start_a_session(self) -> None:
        url = self.get_url(self.url).replace("http:", "ws:")
        ws = await websocket_connect(
            HTTPRequest(url, headers={"Origin": self.get_url("").replace("http:", "https:")})
        )
        assert await ws.read_message() is None
        assert ws.close_code == 4403
        assert not self.terminal.sessions

    @gen_test(timeout=90)
    async def test_interactive_broker_command_and_disconnect(self) -> None:
        nf = NorFab(inventory=str(self.inventory), run_workers=False)
        try:
            nf.start()
            client = nf.make_client()
            version = client.mmi("mmi.service.broker", "show_broker_version")[
                "results"
            ]["norfab"]
            url = self.get_url(self.url).replace("http:", "ws:")
            ws = await websocket_connect(
                HTTPRequest(url, headers={"Origin": self.get_url("")})
            )
            await ws.write_message(
                json.dumps({"rows": 24, "cols": 100})
            )
            await self.read_until(ws, "nf#")
            await ws.write_message("show norfab broker version\r")
            await self.read_until(ws, version)
            await ws.write_message("shell\r")
            await self.read_until(ws, "Host shell commands are disabled")
            session = next(iter(self.terminal.sessions))
            process = session.process
            ws.close()
            await asyncio.wait_for(session.finished.wait(), timeout=10)
            assert not process.isalive()
            assert not self.terminal.sessions
        finally:
            await self.terminal.stop()
            nf.destroy()
            # Release SQLite handles held by completed client threads on Windows.
            gc.collect()
