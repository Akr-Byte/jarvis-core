"""String-keyed registries shared by coordinating services and adapters.

Opt-in submodule (see ``jarvis_core.domain`` docstring); not imported by
``jarvis_core/__init__`` eagerly. The adapter-capability registry is
``AdapterCapabilityRegistry`` (distinct from ``jarvis_core.CapabilityRegistry``,
the model-profile registry).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Generic, TypeVar

from jarvis_core.domain import KnowledgeProviderKind, WorkflowKey
from jarvis_core.exceptions import (
    AdapterNotFoundError,
    ConfigurationError,
    CoreError,
    KnowledgeError,
    ToolNotFoundError,
    WorkflowNotFoundError,
)
from jarvis_core.interfaces import Adapter, KnowledgeProvider, Tool, Workflow

T = TypeVar("T")


class Registry(Generic[T]):
    """A duplicate-safe, string-keyed collection of factories or objects."""

    def __init__(self, *, missing_error: type[CoreError], label: str) -> None:
        self._items: dict[str, T] = {}
        self._missing_error = missing_error
        self._label = label

    def register(self, key: str, entry: T) -> None:
        if not isinstance(key, str) or not key:
            raise ConfigurationError(f"{self._label} key must be a non-empty string")
        if key in self._items:
            raise ConfigurationError(f"{self._label} '{key}' is already registered")
        self._items[key] = entry

    def get(self, key: str) -> T:
        try:
            return self._items[key]
        except KeyError as exc:
            raise self._missing_error(
                f"No {self._label} registered for '{key}'"
            ) from exc

    def list(self) -> list[str]:
        return sorted(self._items)

    def clear(self) -> None:
        self._items.clear()

    def __contains__(self, key: object) -> bool:
        return key in self._items


AdapterEntry = Adapter | Callable[..., Adapter]


class AdapterRegistry(Registry[AdapterEntry]):
    def __init__(self) -> None:
        super().__init__(missing_error=AdapterNotFoundError, label="adapter")

    def resolve(self, adapter_type: str) -> Adapter:
        """Return the registered adapter, instantiating a factory if needed."""
        entry = self.get(adapter_type)
        if callable(entry):
            return entry()
        return entry


adapter_registry = AdapterRegistry()


class AdapterCapabilityRegistry(Registry[set[str]]):
    def __init__(self) -> None:
        super().__init__(missing_error=ConfigurationError, label="capabilities")

    def register(self, key: str, entry: Iterable[str]) -> None:
        super().register(key, set(entry))

    def add(self, adapter_type: str, capability: str) -> None:
        """Add one capability, creating the adapter entry when absent."""
        if adapter_type in self:
            self.get(adapter_type).add(capability)
        else:
            self.register(adapter_type, {capability})

    def has(self, adapter_type: str, capability: str) -> bool:
        return capability in self.get(adapter_type)


capability_registry = AdapterCapabilityRegistry()

KnowledgeEntry = KnowledgeProvider | Callable[..., KnowledgeProvider]


class KnowledgeRegistry(Registry[KnowledgeEntry]):
    def __init__(self) -> None:
        super().__init__(missing_error=KnowledgeError, label="knowledge provider")

    def register(self, key: str | KnowledgeProviderKind, entry: KnowledgeEntry) -> None:
        super().register(
            key.value if isinstance(key, KnowledgeProviderKind) else key, entry
        )

    def resolve(self, key: str | KnowledgeProviderKind) -> KnowledgeProvider:
        """Return the registered provider, instantiating a factory if needed."""
        entry = self.get(key.value if isinstance(key, KnowledgeProviderKind) else key)
        if callable(entry):
            return entry()
        return entry


knowledge_registry = KnowledgeRegistry()

ToolEntry = Tool | Callable[..., Tool]


class ToolRegistry(Registry[ToolEntry]):
    def __init__(self) -> None:
        super().__init__(missing_error=ToolNotFoundError, label="tool")

    def resolve(self, name: str) -> Tool:
        """Return the registered tool, instantiating a factory if needed."""
        entry = self.get(name)
        if callable(entry):
            return entry()
        return entry


tool_registry = ToolRegistry()

WorkflowEntry = Workflow | Callable[..., Workflow]


class WorkflowRegistry(Registry[WorkflowEntry]):
    def __init__(self) -> None:
        super().__init__(missing_error=WorkflowNotFoundError, label="workflow")

    def register(self, key: str | WorkflowKey, entry: WorkflowEntry) -> None:
        super().register(key.value if isinstance(key, WorkflowKey) else key, entry)

    def resolve(self, key: str | WorkflowKey) -> Workflow:
        """Return the registered workflow, instantiating a factory if needed."""
        entry = self.get(key.value if isinstance(key, WorkflowKey) else key)
        if callable(entry):
            return entry()
        return entry


workflow_registry = WorkflowRegistry()
