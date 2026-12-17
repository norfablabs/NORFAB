"""Exercise NFWeb chat against a disposable native client and broker."""

import gc
import json
import socket
import tempfile
from pathlib import Path

from tornado.httpclient import HTTPRequest
from tornado.testing import AsyncHTTPTestCase, gen_test
from tornado.web import Application
from tornado.websocket import websocket_connect

from norfab.clients.nfweb.ai import ChatApplication
from norfab.core.nfapi import NorFab


class TestNFWebChat(AsyncHTTPTestCase):
    def get_app(self) -> Application:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(gc.collect)
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            endpoint = f"tcp://127.0.0.1:{port.getsockname()[1]}"
        inventory = Path(folder.name) / "inventory.yaml"
        inventory.write_text(
            f"broker:\n  endpoint: {endpoint}\n  zmq_auth: false\n"
            "topology:\n  broker: true\n  workers: []\nworkers: {}\n"
            "client:\n  agent_profiles:\n    limited:\n"
            "      llm: {provider: openai, model: gpt-4o-mini, api_key: unused, "
            "base_url: 'http://127.0.0.1:1/v1'}\n"
            "      guardrails: {max_input_chars: 1}\n    another: {}\n",
            encoding="utf-8",
        )
        nf = NorFab(inventory=str(inventory), run_workers=False)
        self.addCleanup(nf.destroy)
        nf.start()
        self.chat = ChatApplication(nf.make_client())
        return Application(self.chat.routes())

    @gen_test(timeout=60)
    async def test_rejects_non_http_origin(self) -> None:
        url = self.get_url("/api/v1/ai/session").replace("http:", "ws:")
        origin = self.get_url("").replace("http:", "https:")
        ws = await websocket_connect(HTTPRequest(url, headers={"Origin": origin}))
        assert await ws.read_message() is None
        assert ws.close_code == 4403

    @gen_test(timeout=60)
    async def test_inventory_profiles_and_native_guardrails(self) -> None:
        url = self.get_url("/api/v1/ai/session").replace("http:", "ws:")
        ws = await websocket_connect(
            HTTPRequest(url, headers={"Origin": self.get_url("")})
        )
        try:
            assert json.loads(await ws.read_message()) == {
                "type": "ready",
                "profiles": ["limited", "another"],
            }
            for message in (
                {"profile": "unknown", "text": "hello"},
                {"profile": "limited", "text": "hello", "thread_id": "other"},
                {"profile": "limited", "text": " "},
            ):
                await ws.write_message(message)
                assert json.loads(await ws.read_message())["type"] == "error"
            await ws.write_message({"profile": "limited", "text": "hello"})
            assert json.loads(await ws.read_message()) == {
                "type": "error",
                "text": "guardrail max_input_chars exceeded",
            }
        finally:
            ws.close()
            await self.chat.stop()
