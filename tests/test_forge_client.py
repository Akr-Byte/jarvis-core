from collections.abc import Callable
from typing import Any

import httpx
import pytest

from jarvis_core.domain import ForgeScope, InboundEvent, InboundMessage
from jarvis_core.exceptions import ForgeCoreError
from jarvis_core.forge_client import ForgeClient

pytestmark = pytest.mark.asyncio

SCOPE = ForgeScope(organization_id="org-1", bot_id="bot-1", conversation_id="conv-1")
Handler = Callable[[httpx.Request], httpx.Response]


def build_client(handler: Handler, **kwargs: Any) -> ForgeClient:
    transport = httpx.MockTransport(handler)
    http_client = httpx.AsyncClient(transport=transport)
    return ForgeClient(
        "https://forge.example/",
        "secret-key",
        adapter_type="slack",
        client=http_client,
        **kwargs,
    )


def inbound_event() -> InboundEvent:
    return InboundEvent(
        adapter_type="slack",
        scope=SCOPE,
        event_type="message.received",
        external_event_id="evt-1",
    )


def inbound_message() -> InboundMessage:
    return InboundMessage(
        adapter_type="slack",
        scope=SCOPE,
        external_message_id="msg-1",
        external_conversation_id="conv-ext-1",
        principal_id="user-1",
        text="hello",
    )


async def test_client_sends_auth_and_scope_headers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    client = build_client(
        handler,
        bot_id="bot-1",
        connection_id="conn-1",
        principal_id="user-1",
    )
    result = await client.post_inbound_message(inbound_message())

    assert result == {"ok": True}
    assert len(seen) == 1
    headers = seen[0].headers
    assert headers["X-Forge-API-Key"] == "secret-key"
    assert headers["X-Forge-Adapter-Type"] == "slack"
    assert headers["X-Forge-Bot-ID"] == "bot-1"
    assert headers["X-Forge-Connection-ID"] == "conn-1"
    assert headers["X-Forge-Principal-ID"] == "user-1"
    assert seen[0].url.path == "/api/v1/inbound/messages"


async def test_optional_headers_are_omitted_when_unset() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    client = build_client(handler)
    await client.health()

    headers = seen[0].headers
    assert "X-Forge-Bot-ID" not in headers
    assert "X-Forge-Connection-ID" not in headers
    assert "X-Forge-Principal-ID" not in headers
    assert seen[0].url.path == "/health"


async def test_client_methods_target_expected_paths() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"created": True})

    client = build_client(handler)
    assert await client.post_inbound_event(inbound_event()) == {"created": True}
    assert await client.create_conversation({"bot_id": "bot-1"}) == {"created": True}
    assert await client.append_message({"conversation_id": "conv-1", "text": "hi"}) == {
        "created": True
    }
    assert await client.search_knowledge({"query": "docs", "namespace": "mem"}) == {
        "created": True
    }

    assert [request.url.path for request in seen] == [
        "/api/v1/inbound/events",
        "/api/v1/platform/conversations",
        "/api/v1/platform/conversations/conv-1/messages",
        "/api/v1/platform/knowledge/search",
    ]


async def test_client_raises_forge_error_with_response_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="service unavailable")

    client = build_client(handler)
    with pytest.raises(ForgeCoreError, match=r"503.*service unavailable"):
        await client.health()


async def test_client_returns_empty_dict_for_empty_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    client = build_client(handler)
    assert await client.search_knowledge({"query": "docs"}) == {}
