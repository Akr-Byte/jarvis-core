"""HTTP client used by external adapter services to talk to Forge."""

from __future__ import annotations

from types import TracebackType
from typing import TYPE_CHECKING, Any

import httpx

from jarvis_core.domain import InboundEvent, InboundMessage
from jarvis_core.exceptions import ForgeCoreError

if TYPE_CHECKING:
    from typing import Self

EVENTS_PATH = "/api/v1/inbound/events"
MESSAGES_PATH = "/api/v1/inbound/messages"
CONVERSATIONS_PATH = "/api/v1/platform/conversations"
KNOWLEDGE_SEARCH_PATH = "/api/v1/platform/knowledge/search"
HEALTH_PATH = "/health"


class ForgeClient:
    """Async client that authenticates and scopes adapter-to-Forge requests."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        adapter_type: str,
        bot_id: str | None = None,
        connection_id: str | None = None,
        principal_id: str | None = None,
        timeout: float = 15.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.adapter_type = adapter_type
        self.bot_id = bot_id
        self.connection_id = connection_id
        self.principal_id = principal_id
        self.timeout = timeout
        headers = self._build_headers()
        if client is not None:
            self._client = client
            self._client.headers.update(headers)
        else:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=timeout,
            )

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "X-Forge-API-Key": self._api_key,
            "X-Forge-Adapter-Type": self.adapter_type,
        }
        if self.bot_id is not None:
            headers["X-Forge-Bot-ID"] = self.bot_id
        if self.connection_id is not None:
            headers["X-Forge-Connection-ID"] = self.connection_id
        if self.principal_id is not None:
            headers["X-Forge-Principal-ID"] = self.principal_id
        return headers

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = await self._client.request(method, self._url(path), json=json)
        if not response.is_success:
            raise ForgeCoreError(
                f"Forge API {method} {path} failed with {response.status_code}: {response.text}"
            )
        if not response.content:
            return {}
        payload: Any = response.json()
        if isinstance(payload, dict):
            return {str(key): value for key, value in payload.items()}
        return {"result": payload}

    async def post_inbound_event(self, event: InboundEvent) -> dict[str, Any]:
        return await self._request(
            "POST", EVENTS_PATH, json=event.model_dump(mode="json")
        )

    async def post_inbound_message(self, message: InboundMessage) -> dict[str, Any]:
        return await self._request(
            "POST", MESSAGES_PATH, json=message.model_dump(mode="json")
        )

    async def create_conversation(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", CONVERSATIONS_PATH, json=payload)

    async def append_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        conversation_id = payload.get("conversation_id")
        if conversation_id:
            path = f"{CONVERSATIONS_PATH}/{conversation_id}/messages"
        else:
            path = f"{CONVERSATIONS_PATH}/messages"
        return await self._request("POST", path, json=payload)

    async def search_knowledge(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", KNOWLEDGE_SEARCH_PATH, json=payload)

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", HEALTH_PATH)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        del exc_type, exc, tb
        await self.aclose()
