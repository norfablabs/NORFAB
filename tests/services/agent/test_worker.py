import os

import pytest

from norfab.core.client import NFPClient

pytestmark = [
    pytest.mark.agentservice,
    pytest.mark.skipif(
        not os.environ.get("OPENROUTER_API_KEY"), reason="OpenRouter API key required"
    ),
]


class TestInvoke:
    def test_rejects_both_selectors(self, nfclient: NFPClient) -> None:
        response = nfclient.run_job(
            service="agent",
            task="invoke",
            workers="agent-worker-1",
            kwargs={
                "agent_profile": "echo",
                "agent_file": "nf://agents/sample_echo.yaml",
                "instructions": "Call echo.",
            },
        )["agent-worker-1"]
        assert response["failed"]
        assert "select one agent profile or agent file" in str(response["errors"])

    def test_unnamed_definition_requires_name(self, nfclient: NFPClient) -> None:
        response = nfclient.run_job(
            service="agent",
            task="invoke",
            workers="agent-worker-1",
            kwargs={
                "agent_file": "nf://agents/client_agent_interface_health_checker.yaml",
                "instructions": "Check interface health.",
            },
        )["agent-worker-1"]
        assert response["failed"]
        assert "agent name is required" in str(response["errors"])

    def test_name_rejects_definition_url(self, nfclient: NFPClient) -> None:
        response = nfclient.run_job(
            service="agent",
            task="invoke",
            workers="agent-worker-1",
            kwargs={"name": "nf://agents/sample_echo.md", "instructions": "Call echo."},
        )["agent-worker-1"]
        assert response["failed"]
        assert "string_pattern_mismatch" in str(response["errors"])

    @pytest.mark.parametrize(
        ("selector", "tool_name"),
        [
            ({"agent_file": "nf://agents/sample_echo.yaml"}, "echo"),
            ({"agent_file": "nf://agents/sample_echo.md"}, "echo"),
            ({"agent_profile": "echo"}, "echo"),
            ({"agent_profile": "echo-discovered"}, "service_filesharing__task_echo"),
        ],
    )
    def test_invokes_published_definition(
        self, selector: dict[str, str], tool_name: str, nfclient: NFPClient
    ) -> None:
        response = nfclient.run_job(
            service="agent",
            task="invoke",
            workers="agent-worker-1",
            kwargs={
                **selector,
                "instructions": f"Call {tool_name} once and summarize its result.",
                "verbose_result": True,
            },
        )["agent-worker-1"]
        assert not response["failed"], response["errors"]
        assert any(
            message["name"] == tool_name
            and "filesharing-worker-1:echo" in message["content"]
            for message in response["result"]["messages"]
            if message["type"] == "tool"
        )

    @pytest.mark.parametrize(
        "definition",
        ["client_agent_interface_health_checker.yaml", "published_interface_check.md"],
        ids=["inline-template", "published-template"],
    )
    def test_invokes_interface_health_worker(
        self, nfclient: NFPClient, definition: str
    ) -> None:
        response = nfclient.run_job(
            service="agent",
            task="invoke",
            workers="agent-worker-1",
            kwargs={
                "agent_file": f"nf://agents/{definition}",
                "name": "interface-health",
                "instructions": (
                    "Use retrieve_interfaces_details with FC exactly fn-ceos-sp-1. "
                    "Set interface_name to Management0 and summarize its observed state in one sentence."
                ),
                "verbose_result": True,
            },
        )["agent-worker-1"]
        assert not response["failed"], response["errors"]
        assert any(
            message["name"] == "retrieve_interfaces_details"
            and "fn-ceos-sp-1" in message["content"]
            and "show interface Management0" in message["content"]
            and "Management0 is up, line protocol is up" in message["content"]
            for message in response["result"]["messages"]
            if message["type"] == "tool"
        )
