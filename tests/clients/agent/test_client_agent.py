import os
from pathlib import Path

import pytest
from langchain_core.messages import ToolMessage
from pydantic import ValidationError

from norfab.core.client import NFPClient

pytestmark = [
    pytest.mark.clientagent,
    pytest.mark.skipif(
        not os.environ.get("OPENROUTER_API_KEY"), reason="OpenRouter API key required"
    ),
]


class TestListTools:
    def test_lists_native_and_norfab_tools(self, nfclient: NFPClient) -> None:
        agent = nfclient.get_agent(agent_profile="interfaces_check_agent")
        names = {name for tool in agent.list_tools() for name in tool}
        assert {
            "ls",
            "read_file",
            "write_file",
            "edit_file",
            "glob",
            "grep",
            "delete",
            "task",
            "retrieve_interfaces_details",
        } <= names
        assert "execute" not in names
        assert not any(name.startswith("service_") for name in names)
        assert {name for tool in agent.list_tools("*_file") for name in tool} == {
            "read_file",
            "write_file",
            "edit_file",
        }

    def test_applies_policy_to_schemas_and_dispatch(self, nfclient: NFPClient) -> None:
        profiles = nfclient.inventory.client["agent_profiles"]
        profiles["policy-test"] = {
            "tools": {
                "norfab_services": [
                    {"service": "nornir", "tasks": ["echo"], "action": "reject"},
                    {"service": "*", "tasks": ["echo"]},
                ],
                "service_echo": {
                    "description": "Echo from an allowed NorFab service.",
                    "input_schema": {
                        "properties": {"sleep": {"type": "integer", "minimum": 0}},
                        "required": ["sleep"],
                        "additionalProperties": False,
                    },
                    "norfab": {"task": "echo"},
                },
            }
        }
        try:
            agent = nfclient.get_agent(agent_profile="policy-test")
        finally:
            del profiles["policy-test"]
        names = {
            name for tool in agent.list_tools("service_*__task_*") for name in tool
        }
        assert "service_filesharing__task_echo" in names
        assert "service_nornir__task_echo" not in names
        assert all(name.endswith("__task_echo") for name in names)

        # Call the real tool directly so model behavior cannot hide a dispatch bug.
        tool = next(tool for tool in agent.tools if tool.name == "service_echo")
        services = tool.args_schema["properties"]["service"]["enum"]
        assert "filesharing" in services
        assert "nornir" not in services
        with pytest.raises(ValueError, match="NorFab service 'nornir' is not allowed"):
            tool.invoke({"service": "nornir", "sleep": 0})
        with pytest.raises(ValidationError, match="required property"):
            tool.invoke({"service": "filesharing"})
        with pytest.raises(ValidationError, match="not of type 'integer'"):
            tool.invoke({"service": "filesharing", "sleep": "0"})
        assert "filesharing-worker-1:echo" in str(
            tool.invoke({"service": "filesharing", "sleep": 0})
        )


class TestGetAgent:
    def test_rejects_both_selectors(self, nfclient: NFPClient) -> None:
        with pytest.raises(ValueError, match="select one agent profile or agent file"):
            nfclient.get_agent(
                agent_profile="default", agent_file="nf://agents/sample_echo.md"
            )

    def test_one_published_file_loads_as_two_named_agents(
        self, nfclient: NFPClient
    ) -> None:
        first = nfclient.get_agent(
            agent_file="nf://agents/sample_echo.md", name="echo-first"
        )
        second = nfclient.get_agent(
            agent_file="nf://agents/sample_echo.md", name="echo-second"
        )
        assert first.profile == "echo-first"
        assert second.profile == "echo-second"
        assert first is not second
        assert (
            nfclient.get_agent(
                agent_file="nf://agents/sample_echo.md", name="echo-first"
            )
            is first
        )

    def test_unnamed_published_file_requires_name(self, nfclient: NFPClient) -> None:
        with pytest.raises(ValueError, match="agent name is required"):
            nfclient.get_agent(
                agent_file="nf://agents/client_agent_interface_health_checker.yaml"
            )

    def test_missing_profile_file_is_not_cached(
        self, nfclient: NFPClient, tmp_path: Path
    ) -> None:
        profiles = nfclient.inventory.client["agent_profiles"]
        profiles["missing-definition-test"] = {
            "from_yaml_file": str(tmp_path / "missing.yaml")
        }
        try:
            with pytest.raises(FileNotFoundError):
                nfclient.get_agent("missing-definition-test")
            assert "missing-definition-test" not in nfclient.agents
        finally:
            del profiles["missing-definition-test"]

    def test_invokes_default_profile(self, nfclient: NFPClient) -> None:
        agent = nfclient.get_agent(profile="default")

        answer = agent.invoke("Tell me who you are in 5 words")
        assert answer and isinstance(answer, str), f"Unexpected answer: '{answer}'"

    @pytest.mark.parametrize("profile", ["sample_echo_yaml", "sample_echo_markdown"])
    def test_invokes_file_profile(self, nfclient: NFPClient, profile: str) -> None:
        agent = nfclient.get_agent(agent_profile=profile)
        payload = agent.invoke(
            "Call echo once and summarize its result.", verbose_result=True
        )
        assert any(
            message.name == "echo" and "filesharing-worker-1:echo" in message.text
            for message in payload["messages"]
            if isinstance(message, ToolMessage)
        )

    def test_invokes_interface_health_profile(self, nfclient: NFPClient) -> None:
        agent = nfclient.get_agent(agent_profile="interfaces_check_agent")
        payload = agent.invoke(
            "Use retrieve_interfaces_details with FC exactly fn-ceos-sp-1. "
            "Set interface_name to Management0 and summarize its observed state in one sentence.",
            verbose_result=True,
        )
        assert any(
            "fn-ceos-sp-1" in message.text and "line protocol" in message.text
            for message in payload["messages"]
            if isinstance(message, ToolMessage)
        )
