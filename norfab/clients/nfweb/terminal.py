"""Interactive NFCLI sessions for trusted NFWeb operators."""

import asyncio
import logging
import os
import sys
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from tornado.websocket import WebSocketClosedError, WebSocketHandler

log = logging.getLogger(__name__)


class TerminalSize(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    rows: int = Field(ge=2, le=500)
    cols: int = Field(ge=2, le=1000)


class TerminalApplication:
    """Run a fixed NFCLI entry point with the active NFWeb inventory."""

    name = "terminal"

    def __init__(self, inventory: str, base_dir: str, broker: str) -> None:
        self.command = [
            sys.executable,
            "-m",
            "norfab.clients.nfweb.shell",
            inventory,
            base_dir,
            broker,
        ]
        self.sessions: set[TerminalSocket] = set()

    def routes(self) -> list[Any]:
        return [(r"/api/v1/terminal/session", TerminalSocket, {"terminal": self})]

    def health(self) -> dict[str, Any]:
        return {"status": "ok", "enabled": True}

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        for session in self.sessions.copy():
            session.close(1001, "NFWeb is stopping")
        await asyncio.gather(*(session.finished.wait() for session in self.sessions))


class TerminalSocket(WebSocketHandler):
    """Check access before allocating a terminal. Text carries input, binary carries size."""

    def initialize(self, terminal: TerminalApplication) -> None:
        self.terminal = terminal
        self.process = None
        self.finished = asyncio.Event()
        self.ready = asyncio.Event()
        self.timer = None

    def open(self) -> None:
        origin = self.request.headers.get("Origin", "")
        if origin != f"http://{self.request.host}":
            self.close(4403, "Same-origin HTTP access required")
            return
        if self.request.remote_ip not in ("127.0.0.1", "::1") or (
            self.request.host_name not in ("localhost", "127.0.0.1", "[::1]")
        ):
            self.close(4403, "Use a localhost connection")
            return
        self.timer = asyncio.get_running_loop().call_later(
            15, self.close, 4408, "Terminal startup timed out"
        )

    async def on_message(self, message: str | bytes) -> None:
        if self.timer is None or self.ws_connection is None:
            return
        if len(message) > 65536:
            self.close(1009, "Input too large")
            return
        try:
            if self not in self.terminal.sessions:
                size = TerminalSize.model_validate_json(message)
                if len(self.terminal.sessions) >= 4:
                    self.close(4429, "All CLI sessions are in use")
                    return
                self.terminal.sessions.add(self)
                self.timer.cancel()
                self.stream_task = asyncio.create_task(
                    self.stream(size.rows, size.cols)
                )
                await self.ready.wait()
                return
            if self.process is None:
                return
            if isinstance(message, bytes):
                size = TerminalSize.model_validate_json(message)
                self.process.setwinsize(size.rows, size.cols)
            else:
                await asyncio.to_thread(self.process.write, message)
            self.timer.cancel()
            self.timer = asyncio.get_running_loop().call_later(
                1800, self.close, 4408, "Session idle"
            )
        except ValidationError:
            self.close(4400, "Invalid terminal message")
        except (OSError, EOFError):
            self.close(1000, "Session ended")

    async def stream(self, rows: int, cols: int) -> None:
        try:
            if sys.platform == "win32":
                from winpty import PtyProcess
            else:
                from ptyprocess import PtyProcessUnicode as PtyProcess

            env = dict(os.environ, TERM="xterm-256color")
            self.process = await asyncio.to_thread(
                PtyProcess.spawn,
                self.terminal.command,
                dimensions=(rows, cols),
                env=env,
            )
            if self.ws_connection is None:
                return
            self.ready.set()
            self.timer = asyncio.get_running_loop().call_later(
                1800, self.close, 4408, "Session idle"
            )
            while self.ws_connection is not None:
                data = await asyncio.to_thread(self.process.read, 16384)
                if data:
                    await self.write_message(data)
        except (EOFError, WebSocketClosedError):
            self.close(1000, "Session ended")
        except Exception:
            log.exception("nfcli terminal failed")
            self.close(1011, "CLI failed. Check NFWeb logs and the nfcli extra.")
        finally:
            self.ready.set()
            process, self.process = self.process, None
            try:
                if process is not None:
                    # Unblock the POSIX buffered reader before closing its descriptor.
                    if sys.platform != "win32":
                        await asyncio.to_thread(process.terminate, force=True)
                    await asyncio.to_thread(process.close, force=True)
            finally:
                self.terminal.sessions.discard(self)
                self.finished.set()

    def on_close(self) -> None:
        if self.timer:
            self.timer.cancel()
        if self.process is not None and not self.finished.is_set():
            self.stream_task.cancel()
