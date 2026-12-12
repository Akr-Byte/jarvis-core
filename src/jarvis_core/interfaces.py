"""Provider-neutral interfaces shared by Forge and adapter services.

Opt-in submodule (see ``jarvis_core.domain`` docstring); not imported by
``jarvis_core/__init__`` eagerly.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from jarvis_core.domain import (
    AdapterKind,
    ForgeScope,
    InboundEvent,
    InboundMessage,
    KnowledgeDocument,
    KnowledgeProviderKind,
    ToolDescriptor,
    ToolEffect,
    WorkflowKey,
)

if TYPE_CHECKING:
    from jarvis_core.forge_client import ForgeClient


EventEmitter = Callable[[InboundEvent], Awaitable[None]]


@dataclass
class AdapterContext:
    """Everything an adapter needs to operate inside one connection/bot scope."""

    organization_id: str
    scope: ForgeScope
    client: ForgeClient
    event_emitter: EventEmitter
    bot_id: str | None = None
    connection_id: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    scoped_tool_names: tuple[str, ...] = ()


class Adapter(Protocol):
    """Lifecycle contract for a single adapter type.

    Optional capabilities (messaging, tools, knowledge, workflows) are exposed
    through the other protocols in this package. Calling an unsupported
    operation must raise :class:`jarvis_core.exceptions.AdapterCapabilityError`.
    """

    @property
    def adapter_type(self) -> str: ...

    @property
    def kind(self) -> AdapterKind: ...

    @property
    def version(self) -> str: ...

    def config_schema(self) -> dict[str, Any]:
        """Return a JSON-schema-like description of the adapter configuration."""
        ...

    async def initialize(self, context: AdapterContext) -> None: ...

    async def health_check(self) -> bool: ...

    async def shutdown(self) -> None: ...

    def capabilities(self) -> frozenset[str]: ...


class MessageProvider(Protocol):
    """Optional adapter capability for inbound/outbound messaging.

    Implementations that do not support messaging must raise
    :class:`jarvis_core.exceptions.AdapterCapabilityError` from both methods.
    """

    async def send_message(
        self,
        conversation_id: str,
        text: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    async def receive_message(self, payload: dict[str, Any]) -> InboundMessage: ...


class ToolProvider(Protocol):
    """Optional adapter capability exposing tools to Forge.

    Implementations that do not support tools must raise
    :class:`jarvis_core.exceptions.AdapterCapabilityError` from both methods.
    """

    def list_tools(self) -> tuple[ToolDescriptor, ...]: ...

    async def invoke_tool(
        self,
        name: str,
        args: dict[str, Any],
        context: ToolContext | None = None,
    ) -> dict[str, Any]: ...


@dataclass
class ToolContext:
    """ForgeScope and services made available to a tool invocation."""

    scope: ForgeScope
    config: dict[str, Any] = field(default_factory=dict)
    task: dict[str, Any] = field(default_factory=dict)
    client: ForgeClient | None = None


class Tool(Protocol):
    """A named unit of work with an explicit effect and permission."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def input_schema(self) -> dict[str, Any]: ...

    @property
    def effect(self) -> ToolEffect: ...

    @property
    def permission(self) -> str: ...

    @property
    def requires_approval(self) -> bool: ...

    async def execute(
        self, args: dict[str, Any], context: ToolContext
    ) -> dict[str, Any]: ...


@dataclass
class WorkflowContext:
    """Dependencies injected into a workflow run.

    Gateway, memory, and registry fields are deliberately typed as ``Any`` so
    that this package does not depend on their concrete implementations.
    """

    scope: ForgeScope
    task: dict[str, Any]
    config: dict[str, Any]
    gateway: Any
    memory_adapter: Any
    tool_registry: Any
    knowledge_registry: Any
    forge_client: ForgeClient | None = None
    logger: logging.Logger = field(default_factory=lambda: logging.getLogger(__name__))


class Workflow(Protocol):
    """A product workflow selected by :class:`WorkflowKey`."""

    @property
    def key(self) -> WorkflowKey: ...

    @property
    def description(self) -> str: ...

    @property
    def required_capabilities(self) -> frozenset[str]: ...

    @property
    def adapter_kinds(self) -> frozenset[AdapterKind]: ...

    async def run(
        self, context: WorkflowContext, payload: dict[str, Any]
    ) -> dict[str, Any]: ...


class KnowledgeProvider(Protocol):
    """Search and optional mutation contract for a knowledge backend.

    Read-only implementations (for example static or HTTP-backed providers)
    must raise :class:`jarvis_core.exceptions.KnowledgeError` from ``upsert``.
    """

    @property
    def kind(self) -> KnowledgeProviderKind: ...

    async def search(
        self,
        query: str,
        namespace: str,
        top_k: int = 5,
    ) -> list[KnowledgeDocument]: ...

    async def upsert(
        self, documents: Sequence[KnowledgeDocument], namespace: str
    ) -> None:
        """Persist documents in ``namespace``; read-only providers raise KnowledgeError."""
        ...

    async def health_check(self) -> bool: ...
