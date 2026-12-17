"""Local browser conversations using the shared native NFWeb client."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError
from tornado.websocket import WebSocketHandler

from norfab.models.agent_configuration import AgentProfileName

if TYPE_CHECKING:
    from norfab.core.client import NFPClient


class ChatMessage(BaseModel, extra="forbid"):
    profile: AgentProfileName
    text: str = Field(min_length=1, max_length=16000, pattern=r"\S")


class ChatApplication:
    name = "ai"

    def __init__(self, client: NFPClient) -> None:
        self.client = client
        self.sessions: set[ChatSocket] = set()
        self.turns: dict[str, asyncio.Task] = {}

    def routes(self) -> list:
        return [(r"/api/v1/ai/session", ChatSocket, {"chat": self})]

    def health(self) -> dict:
        return {"status": "ok"}

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        for session in list(self.sessions):
            session.close(1001, "NFWeb is stopping")
        await asyncio.gather(*self.turns.values())


class ChatSocket(WebSocketHandler):
    """One conversation per connection, with no browser-supplied thread IDs."""

    def initialize(self, chat: ChatApplication) -> None:
        self.chat = chat
        self.thread_id = str(uuid4())
        self.profile = None
        self.profiles = []

    @property
    def max_message_size(self) -> int:
        return 128 * 1024

    async def open(self) -> None:
        if (
            self.request.headers.get("Origin") != f"http://{self.request.host}"
            or self.request.remote_ip not in ("127.0.0.1", "::1")
            or self.request.host_name not in ("localhost", "127.0.0.1", "[::1]")
        ):
            self.close(4403, "Open Chat over HTTP on localhost.")
            return
        self.chat.sessions.add(self)
        inventory = self.chat.client.inventory.client or {}
        self.profiles = list(inventory.get("agent_profiles") or {})
        if not self.profiles:
            self.close(4404, "No agent profiles found in client.agent_profiles.")
            return
        if not await asyncio.to_thread(self.dependencies_available):
            self.close(4404, "Install norfab[clientagent] and restart NFWeb.")
            return
        self.emit("ready", profiles=self.profiles)

    @staticmethod
    def dependencies_available() -> bool:
        from norfab.core.agent import HAS_LIBS

        return HAS_LIBS

    def on_close(self) -> None:
        self.chat.sessions.discard(self)

    def emit(self, kind: str, **data: object) -> None:
        if self.ws_connection and not self.ws_connection.is_closing():
            self.write_message({"type": kind, **data})

    def on_message(self, message: str | bytes) -> None:
        try:
            turn = ChatMessage.model_validate_json(message)
        except ValidationError:
            self.emit("error", text="Enter a message of 1 to 16,000 characters.")
            return
        if turn.profile not in self.profiles or self.profile not in (
            None,
            turn.profile,
        ):
            self.emit("error", text="Choose an inventory profile in a new chat.")
            return
        if turn.profile in self.chat.turns:
            self.emit("error", text="This agent is busy. Try again when it finishes.")
            return
        self.profile = turn.profile
        self.chat.turns[turn.profile] = asyncio.create_task(self.run_turn(turn))

    async def run_turn(self, turn: ChatMessage) -> None:
        from norfab.core.agent import AgentProgress

        loop = asyncio.get_running_loop()

        def report(message: str, severity: str = "INFO") -> None:
            status = "Tool failed" if severity == "ERROR" else message
            loop.call_soon_threadsafe(self.progress, status)

        def invoke() -> str:
            agent = self.chat.client.get_agent(agent_profile=turn.profile)
            return agent.invoke(
                turn.text, thread_id=self.thread_id, callbacks=[AgentProgress(report)]
            )

        try:
            answer = await asyncio.to_thread(invoke)
            self.emit("answer", text=answer)
        except Exception as exc:
            # Provider and inventory errors may contain credentials or prompt data.
            reason = "Agent failed. Check the profile and model provider."
            if isinstance(exc, ValueError) and str(exc) in (
                "guardrail max_input_chars exceeded",
                "guardrail max_output_chars exceeded",
                "guardrail max_tool_calls exceeded",
            ):
                reason = str(exc)
            self.emit("error", text=reason)
        finally:
            del self.chat.turns[turn.profile]

    def progress(self, status: str) -> None:
        self.emit("progress", text=status)
