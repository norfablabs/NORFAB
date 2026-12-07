import os
import uuid
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Iterator

import pytest
import yaml
from langchain_core.messages import ToolMessage
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from norfab.core.agent import AgentProgress, NFAgent
from norfab.core.client import NFPClient

pytestmark = pytest.mark.core


class TestKnowledgeBase:
    def test_rebuilds_legacy_collection_and_reopens_by_profile(
        self, nfclient: NFPClient, tmp_path: Path
    ) -> None:
        runbooks = tmp_path / "runbooks"
        runbooks.mkdir()
        source = runbooks / "uplink.md"
        source.write_text("The uplink recovery code is blue-heron.", encoding="utf-8")
        (runbooks / "console.md").write_text(
            "The console access window opens at noon.", encoding="utf-8"
        )
        storage = str(tmp_path / "rag")
        agent_key = sha256(f"{storage}:network".encode()).hexdigest()
        # Seed the old vector layout to exercise replacement on the first open.
        with closing(QdrantClient(path=str(Path(storage, agent_key)))) as qdrant:
            qdrant.create_collection(
                "norfab", VectorParams(size=2, distance=Distance.COSINE)
            )
            qdrant.upsert(
                "norfab",
                [PointStruct(id=0, vector=[1.0, 0.0], payload={"text": "legacy"})],
            )

        config = {
            "llm": {"provider": "ollama", "model": "unused"},
            "rag": {"enabled": True, "sources": [str(runbooks)], "top_k": 1},
        }
        for profile in ("network", "network", "other"):
            agent = NFAgent(nfclient, config, profile=profile, rag_storage_dir=storage)
            try:
                tool = next(t for t in agent.tools if t.name == "norfab_knowledge_base")
                result = tool.invoke({"query": "What is the uplink recovery code?"})
                if profile == "network":
                    assert f"[Source: {source}]" in result
                    assert "blue-heron" in result
                    assert result.count("[Source:") == 1
                else:
                    assert result == "No relevant information found."
            finally:
                agent.close()
            # Reopen without sources so the test depends on the stored index.
            config["rag"].pop("sources", None)


@pytest.fixture
def interface_agent(nfclient: NFPClient) -> Iterator[NFAgent]:
    source = (
        Path(nfclient.inventory.base_dir)
        / "agents"
        / "client_agent_interface_health_checker.yaml"
    )
    config = yaml.safe_load(source.read_text(encoding="utf-8"))
    config["llm"] = nfclient.inventory.client["agent_profiles"]["default"]["llm"]
    agent = NFAgent(nfclient, config, source=str(source))
    try:
        yield agent
    finally:
        agent.close()


@pytest.mark.skipif(
    not os.environ.get("OPENROUTER_API_KEY"), reason="OpenRouter API key required"
)
class TestInvoke:
    @pytest.mark.parametrize(
        ("limit", "value"), [("max_input_chars", 1), ("max_tool_calls", 0)]
    )
    def test_enforces_guardrail_before_dispatch(
        self,
        nfclient: NFPClient,
        caplog: pytest.LogCaptureFixture,
        limit: str,
        value: int,
    ) -> None:
        agent = NFAgent(
            nfclient,
            {
                "llm": nfclient.inventory.client["agent_profiles"]["default"]["llm"],
                "tool_imports": [
                    {"from": "nf://agents/sample_tools.yaml", "select": ["echo"]}
                ],
                "guardrails": {limit: value},
            },
        )
        try:
            with caplog.at_level("INFO", logger="norfab.core.agent"):
                with pytest.raises(ValueError, match=f"guardrail {limit} exceeded"):
                    agent.invoke("Call the echo tool now and report the result.")
            assert "agent running 'filesharing' service, task 'echo'" not in caplog.text
        finally:
            agent.close()

    def test_reads_declared_skill(self, nfclient: NFPClient) -> None:
        agent = NFAgent(
            nfclient,
            {
                "llm": nfclient.inventory.client["agent_profiles"]["default"]["llm"],
                "tool_imports": [],
                "skills": {
                    "interface-review": "nf://agents/skills/interface-review/SKILL.md"
                },
            },
        )
        try:
            payload = agent.invoke(
                "Use read_file to open /skills/interface-review/SKILL.md, "
                "then summarize its instructions.",
                verbose_result=True,
            )
        finally:
            agent.close()
        assert any(
            "Report the administrative state and line protocol separately."
            in message.text
            for message in payload["messages"]
            if isinstance(message, ToolMessage)
        )

    def test_reports_progress_for_fakenos_tool(self, interface_agent: NFAgent) -> None:
        events = []
        payload = interface_agent.invoke(
            "Call retrieve_interfaces_details with FC fn-ceos-sp-1 and "
            "interface_name Management0. Report the link state in one sentence.",
            verbose_result=True,
            callbacks=[AgentProgress(lambda message, **kwargs: events.append(message))],
        )
        assert any(
            "fn-ceos-sp-1" in message.text and "line protocol" in message.text
            for message in payload["messages"]
            if isinstance(message, ToolMessage)
        )
        assert "thinking..." in events
        assert "calling retrieve_interfaces_details" in events
        assert "tool retrieve_interfaces_details completed" in events


@pytest.mark.skipif(
    not os.environ.get("OPENROUTER_API_KEY"), reason="OpenRouter API key required"
)
class TestStream:
    def test_streams_text(self, interface_agent: NFAgent) -> None:
        assert "".join(interface_agent.stream("Reply with one word: ready.")).strip()

    def test_rejects_oversized_final_answer(self, nfclient: NFPClient) -> None:
        agent = NFAgent(
            nfclient,
            {
                "llm": nfclient.inventory.client["agent_profiles"]["default"]["llm"],
                "tool_imports": [],
                "guardrails": {"max_output_chars": 1},
            },
        )
        try:
            with pytest.raises(ValueError, match="max_output_chars"):
                next(agent.stream("Reply with the word ready."))
        finally:
            agent.close()


@pytest.mark.skipif(
    not os.environ.get("OPENROUTER_API_KEY"), reason="OpenRouter API key required"
)
class TestResume:
    def test_resumes_sqlite_conversation_after_reopening(
        self, nfclient: NFPClient
    ) -> None:
        profile = f"agent-test-{uuid.uuid4().hex}"
        config = {
            "llm": nfclient.inventory.client["agent_profiles"]["default"]["llm"],
            "tool_imports": [],
            "memory": {"enabled": True, "backend": "sqlite"},
        }
        agent = NFAgent(nfclient, config, profile=profile)
        try:
            agent.invoke("Remember that the lab router is named branch-a.")
            agent.rename("branch-a")
            agent.reset()
            agent.close()

            agent = NFAgent(nfclient, config, profile=profile)
            assert agent.list_conversations()[0]["thread_id"] == "branch-a"
            agent.resume("branch-a")
            payload = agent.invoke("What name did I give you?", verbose_result=True)
        finally:
            agent.close()
            Path(nfclient.base_dir, f"agent_{profile}.db").unlink(missing_ok=True)
        assert [
            message.text for message in payload["messages"] if message.type == "human"
        ] == [
            "Remember that the lab router is named branch-a.",
            "What name did I give you?",
        ]


class TestParseMarkdown:
    def test_markdown_agent_preserves_prompt_source(self) -> None:
        prompt = "\r\n# Review\r\n---\r\n```yaml\r\na: b\r\n```\r\n"
        definition = NFAgent.parse_markdown(
            "---\r\nname: review\r\n---\r\n" + prompt, "review.md"
        )
        assert definition == {"name": "review", "system_prompt": prompt}

    def test_markdown_agent_uses_last_value_for_duplicate_keys(self) -> None:
        definition = NFAgent.parse_markdown(
            "---\nllm:\n  model: first\n  model: second\n---\n", "review.md"
        )
        assert definition["llm"]["model"] == "second"
