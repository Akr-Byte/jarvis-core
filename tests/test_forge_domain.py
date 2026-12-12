from jarvis_core.domain import (
    AdapterKind,
    EventType,
    ForgeScope,
    InboundEvent,
    InboundMessage,
)


def test_scope_key_is_stable_and_scope_specific() -> None:
    scope = ForgeScope(
        organization_id="org-1",
        workspace_id="ws-1",
        bot_id="bot-1",
        conversation_id="conv-1",
        principal_id="user-1",
    )
    other = scope.model_copy(update={"conversation_id": "conv-2"})

    assert scope.key() == "org-1:ws-1:bot-1:conv-1:user-1"
    assert scope.memory_namespace() == f"mem:{scope.key()}"
    assert other.key() != scope.key()
    assert other.memory_namespace() != scope.memory_namespace()
    assert ForgeScope(organization_id="org-1").key() == "org-1:-:-:-:-"


def test_inbound_message_converts_to_inbound_event() -> None:
    scope = ForgeScope(
        organization_id="org-1", bot_id="bot-1", conversation_id="conv-1"
    )
    message = InboundMessage(
        adapter_type="slack",
        bot_id="bot-1",
        scope=scope,
        external_message_id="msg-1",
        external_conversation_id="conv-ext-1",
        principal_id="user-1",
        text="hello",
        metadata={"channel": "general"},
    )

    event = message.to_inbound_event()

    assert isinstance(event, InboundEvent)
    assert event.adapter_type == "slack"
    assert event.adapter_kind is AdapterKind.MESSAGING
    assert event.event_type == EventType.MESSAGE_RECEIVED.value
    assert event.external_event_id == "msg-1"
    assert event.principal_id == "user-1"
    assert event.scope.key() == scope.key()
    assert event.payload["id"] == message.id
    assert event.payload["text"] == "hello"
    assert event.payload["metadata"] == {"channel": "general"}
