from collections.abc import Callable
from typing import Any

import pytest

from jarvis_core.domain import KnowledgeProviderKind, WorkflowKey
from jarvis_core.exceptions import (
    AdapterNotFoundError,
    ConfigurationError,
    KnowledgeError,
    ToolNotFoundError,
    WorkflowNotFoundError,
)
from jarvis_core.registries import (
    AdapterCapabilityRegistry,
    AdapterRegistry,
    KnowledgeRegistry,
    ToolRegistry,
    WorkflowRegistry,
)


class DummyAdapter:
    adapter_type = "dummy"


class DummyTool:
    name = "dummy"


class DummyWorkflow:
    key = WorkflowKey.ENGINEERING_CODING


class DummyKnowledge:
    kind = KnowledgeProviderKind.STATIC


@pytest.mark.parametrize(
    ("make_registry", "key", "entry", "missing_error"),
    [
        (AdapterRegistry, "dummy", DummyAdapter(), AdapterNotFoundError),
        (ToolRegistry, "dummy", DummyTool(), ToolNotFoundError),
        (
            WorkflowRegistry,
            WorkflowKey.ENGINEERING_CODING.value,
            DummyWorkflow(),
            WorkflowNotFoundError,
        ),
        (
            KnowledgeRegistry,
            KnowledgeProviderKind.STATIC.value,
            DummyKnowledge(),
            KnowledgeError,
        ),
        (AdapterCapabilityRegistry, "scm", {"webhooks"}, ConfigurationError),
    ],
)
def test_registry_lifecycle(
    make_registry: Callable[[], Any],
    key: str,
    entry: Any,
    missing_error: type[Exception],
) -> None:
    registry = make_registry()
    assert registry.list() == []

    registry.register(key, entry)
    assert registry.get(key) == entry
    assert registry.list() == [key]
    assert key in registry

    with pytest.raises(ConfigurationError, match="already registered"):
        registry.register(key, entry)

    with pytest.raises(missing_error):
        registry.get("missing")

    registry.clear()
    assert registry.list() == []
    assert key not in registry


def test_registries_normalize_enum_keys_to_plain_strings() -> None:
    workflows = WorkflowRegistry()
    workflows.register(WorkflowKey.CONVERSATION_ASSISTANT, DummyWorkflow())
    assert workflows.list() == [WorkflowKey.CONVERSATION_ASSISTANT.value]

    knowledge = KnowledgeRegistry()
    knowledge.register(KnowledgeProviderKind.HTTP, DummyKnowledge())
    assert knowledge.list() == [KnowledgeProviderKind.HTTP.value]


def test_registries_resolve_factories() -> None:
    adapters = AdapterRegistry()
    adapters.register("dummy", lambda: DummyAdapter())
    tools = ToolRegistry()
    tools.register("dummy", lambda: DummyTool())

    assert isinstance(adapters.resolve("dummy"), DummyAdapter)
    assert isinstance(tools.resolve("dummy"), DummyTool)


def test_capability_registry_add_and_has() -> None:
    capabilities = AdapterCapabilityRegistry()
    capabilities.add("slack", "messaging")
    capabilities.add("slack", "tools")

    assert capabilities.get("slack") == {"messaging", "tools"}
    assert capabilities.has("slack", "messaging")
    assert not capabilities.has("slack", "knowledge")
