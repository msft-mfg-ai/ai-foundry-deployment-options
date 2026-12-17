import asyncio
import json
import os
import uuid

import httpx
import pytest
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import MCPTool, PromptAgentDefinition
from azure.identity import DefaultAzureCredential
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from normalize import env_value

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def credential():
    with DefaultAzureCredential() as value:
        yield value


def setting(name):
    value = env_value(name)
    assert value, f"{name} must be configured for live tests"
    return value


def project_endpoint():
    if "FOUNDRY_PROJECT_ENDPOINT" in os.environ:
        return setting("FOUNDRY_PROJECT_ENDPOINT")
    return project_setting("FOUNDRY_PROJECT_ENDPOINTS")


def project_setting(name):
    values = json.loads(setting(name))
    index = int(os.environ.get("TEST_PROJECT_INDEX", "0"))
    assert 0 <= index < len(values), "TEST_PROJECT_INDEX must select a configured project (zero-based)"
    return values[index]


def protocol_aliases(model_format):
    aliases = json.loads(setting("AZURE_AI_GATEWAY_ALIASES"))
    formats = json.loads(env_value("AZURE_AI_GATEWAY_MODEL_FORMATS", "{}"))
    return [alias for alias in aliases if formats.get(alias, "OpenAI") == model_format]


def selected_model(model_format="OpenAI"):
    aliases = protocol_aliases(model_format)
    if not aliases:
        pytest.skip(f"No {model_format} models intentionally configured")
    model = env_value("TEST_ANTHROPIC_MODEL" if model_format == "Anthropic" else "TEST_MODEL", aliases[0])
    assert model in aliases, f"Test model must name a configured {model_format} alias"
    return model


def test_native_gateway_requires_authentication():
    url = setting("AZURE_AI_GATEWAY_ENDPOINT").rstrip("/") + "/default/models/openai/v1/chat/completions"
    model = selected_model()
    response = httpx.post(url, json={
        "model": model, "messages": [{"role": "user", "content": "Hello"}],
    }, timeout=30)
    assert response.status_code in (401, 403), response.text


def test_authorized_model_discovery_and_inference(credential):
    base = setting("AZURE_AI_GATEWAY_MODEL_BASE_URL").rstrip("/")
    headers = {"Authorization": "Bearer " + credential.get_token("https://azure-api.net/aigateway/.default").token}
    aliases = protocol_aliases("OpenAI")
    assert aliases, "At least one alias is required"
    model = selected_model()
    assert model in aliases, "TEST_MODEL must name a configured alias"
    with httpx.Client(headers=headers, timeout=120) as client:
        gateway_id = setting("AZURE_AI_GATEWAY_RESOURCE_ID")
        catalog = client.get(
            f"https://management.azure.com{gateway_id}/workspaces/default/aliases",
            params={"api-version": "2025-09-01-preview"},
            headers={"Authorization": "Bearer " + credential.get_token("https://management.azure.com/.default").token},
        )
        catalog.raise_for_status()
        assert model in {entry["properties"]["aliasName"] for entry in catalog.json()["value"]}
        result = client.post(base + "/chat/completions", json={
            "model": model, "messages": [{"role": "user", "content": "Say hello."}],
            "max_completion_tokens": 128,
        })
        result.raise_for_status()
        assert result.json()["choices"]


@pytest.mark.parametrize("model_format", ["OpenAI", "Anthropic"], ids=["openai", "anthropic"])
@pytest.mark.parametrize("use_mcp", [False, True], ids=["model", "project-mcp"])
def test_foundry_prompt_agent_byom(credential, use_mcp, model_format):
    name = "native-gateway-smoke-" + uuid.uuid4().hex[:12]
    model = selected_model(model_format)
    connection = project_setting(
        "FOUNDRY_ANTHROPIC_CONNECTION_NAMES" if model_format == "Anthropic" else "FOUNDRY_MODEL_CONNECTION_NAMES"
    )
    with AIProjectClient(endpoint=project_endpoint(), credential=credential) as project:
        agent = None
        conversation = None
        tools = []
        prompt = "Reply with exactly: native-gateway-ok"
        if use_mcp:
            endpoints = json.loads(setting("AZURE_AI_GATEWAY_MCP_ENDPOINTS"))
            if not endpoints:
                pytest.skip("No MCP servers intentionally configured")
            server = setting("TEST_MCP_SERVER")
            tool = setting("TEST_MCP_TOOL")
            arguments = json.loads(setting("TEST_MCP_ARGUMENTS_JSON"))
            mcp_connection = project.connections.get(project_setting("FOUNDRY_MCP_CONNECTION_NAMES")[server])
            tools = [MCPTool(
                server_label="native_gateway", server_url=endpoints[server],
                project_connection_id=mcp_connection.id,
                allowed_tools=[tool], require_approval="never",
            )]
            prompt = f"First call {tool} with arguments {json.dumps(arguments)}, then reply exactly: native-gateway-ok"
        try:
            agent = project.agents.create_version(
                agent_name=name,
                definition=PromptAgentDefinition(
                    model=f"{connection}/{model}", instructions="Reply with exactly: native-gateway-ok",
                    tools=tools,
                ),
            )
            with project.get_openai_client() as client:
                conversation = client.conversations.create()
                response = client.responses.create(
                    conversation=conversation.id, input=prompt,
                    extra_body={"agent_reference": {"name": name, "type": "agent_reference"}},
                )
                assert response.status == "completed", response
                assert "native-gateway-ok" in response.output_text
                if use_mcp:
                    calls = [item for item in response.output if item.type == "mcp_call" and item.name == tool]
                    assert calls, "Agent must invoke the configured safe tool through its project connection"
                    assert all(not call.error for call in calls), calls
        finally:
            try:
                if conversation is not None:
                    with project.get_openai_client() as client:
                        client.conversations.delete(conversation.id)
            finally:
                if agent is not None:
                    project.agents.delete_version(agent_name=name, agent_version=agent.version)


def test_native_anthropic_messages(credential):
    aliases = protocol_aliases("Anthropic")
    if not aliases:
        pytest.skip("No Anthropic models intentionally configured")
    url = setting("AZURE_AI_GATEWAY_ANTHROPIC_BASE_URL").rstrip("/") + "/messages"
    headers = {
        "Authorization": "Bearer " + credential.get_token("https://azure-api.net/aigateway/.default").token,
        "anthropic-version": "2023-06-01",
    }
    with httpx.Client(timeout=180) as client:
        for model in aliases:
            body = {
                "model": model, "max_tokens": 64,
                "messages": [{"role": "user", "content": "Reply with a short hello."}],
            }
            anonymous = client.post(url, headers={"anthropic-version": "2023-06-01"}, json=body)
            assert anonymous.status_code in (401, 403), anonymous.text
            response = client.post(url, headers=headers, json=body)
            response.raise_for_status()
            message = response.json()
            assert message["type"] == "message"
            assert any(item["type"] == "text" and item["text"] for item in message["content"])


def test_native_mcp_discovery_and_safe_call(credential):
    endpoints = json.loads(setting("AZURE_AI_GATEWAY_MCP_ENDPOINTS"))
    if not endpoints:
        pytest.skip("No MCP servers intentionally configured")
    server = setting("TEST_MCP_SERVER")
    tool = setting("TEST_MCP_TOOL")
    assert server in endpoints, "TEST_MCP_SERVER must name a configured MCP server"
    arguments = json.loads(setting("TEST_MCP_ARGUMENTS_JSON"))
    token = credential.get_token("https://azure-api.net/aigateway/.default").token

    async def invoke():
        async with streamablehttp_client(
            endpoints[server], headers={"Authorization": f"Bearer {token}"}
        ) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listing = await session.list_tools()
                assert listing.tools, "An empty tool list is not proof of readiness"
                assert tool in {entry.name for entry in listing.tools}
                result = await session.call_tool(tool, arguments)
                assert not result.isError, result

    asyncio.run(invoke())
    with AIProjectClient(endpoint=project_endpoint(), credential=credential) as project:
        connection = project.connections.get(project_setting("FOUNDRY_MCP_CONNECTION_NAMES")[server])
        assert connection.target.rstrip("/") == endpoints[server].rstrip("/")
