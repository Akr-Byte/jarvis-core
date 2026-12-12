import pytest

from jarvis_core.domain import AutonomyMode, ForgeScope, ToolEffect
from jarvis_core.policy_scope import ForgeToolPermission, ScopePolicy, evaluate_action

SCOPE = ForgeScope(organization_id="org-1", bot_id="bot-1", conversation_id="conv-1")


def test_observe_denies_mutations_and_publication() -> None:
    read = evaluate_action("tool.read", SCOPE, autonomy_mode=AutonomyMode.OBSERVE)
    write = evaluate_action(
        "tool.write", SCOPE, autonomy_mode=AutonomyMode.OBSERVE, effect=ToolEffect.WRITE
    )
    publish = evaluate_action(
        "publish.comment", SCOPE, autonomy_mode=AutonomyMode.OBSERVE
    )

    assert read.allowed and not read.requires_approval
    assert not write.allowed and not write.requires_approval
    assert not publish.allowed
    assert write.reason and publish.reason


def test_suggest_allows_reads_only_and_never_publishes() -> None:
    policy = ScopePolicy(tool_permissions={"publish_tool": ForgeToolPermission.ALLOW})
    read = evaluate_action("tool.read", SCOPE, autonomy_mode=AutonomyMode.SUGGEST)
    write = evaluate_action(
        "tool.write", SCOPE, autonomy_mode=AutonomyMode.SUGGEST, effect=ToolEffect.WRITE
    )
    publish = evaluate_action(
        "publish_tool", SCOPE, autonomy_mode=AutonomyMode.SUGGEST, policy=policy
    )

    assert read.allowed and not read.requires_approval
    assert not write.allowed
    assert not publish.allowed


@pytest.mark.parametrize(
    "effect",
    [ToolEffect.READ, ToolEffect.WRITE],
)
def test_assisted_allows_local_actions(effect: ToolEffect) -> None:
    decision = evaluate_action(
        "tool.call", SCOPE, autonomy_mode=AutonomyMode.ASSISTED, effect=effect
    )

    assert decision.allowed and not decision.requires_approval


def test_assisted_requires_approval_for_external_and_destructive() -> None:
    external = evaluate_action(
        "issue.comment",
        SCOPE,
        autonomy_mode=AutonomyMode.ASSISTED,
        effect=ToolEffect.EXTERNAL,
        tool="comment",
    )
    destructive = evaluate_action(
        "issue.delete",
        SCOPE,
        autonomy_mode=AutonomyMode.ASSISTED,
        effect=ToolEffect.DESTRUCTIVE,
        tool="delete",
    )

    assert external.allowed and external.requires_approval
    assert destructive.allowed and destructive.requires_approval


def test_explicit_tool_permissions_override_approval() -> None:
    policy = ScopePolicy(
        tool_permissions={
            "comment": ForgeToolPermission.ALLOW,
            "delete": ForgeToolPermission.ALLOW,
            "draft": ForgeToolPermission.REQUIRE_APPROVAL,
        }
    )
    external = evaluate_action(
        "issue.comment",
        SCOPE,
        autonomy_mode=AutonomyMode.ASSISTED,
        effect=ToolEffect.EXTERNAL,
        tool="comment",
        policy=policy,
    )
    destructive = evaluate_action(
        "issue.delete",
        SCOPE,
        autonomy_mode=AutonomyMode.AUTONOMOUS,
        effect=ToolEffect.DESTRUCTIVE,
        tool="delete",
        policy=policy,
    )
    forced = evaluate_action(
        "draft.write",
        SCOPE,
        autonomy_mode=AutonomyMode.AUTONOMOUS,
        tool="draft",
        policy=policy,
    )

    assert external.allowed and not external.requires_approval
    assert destructive.allowed and not destructive.requires_approval
    assert forced.allowed and forced.requires_approval


def test_autonomous_defaults_and_denies() -> None:
    destructive = evaluate_action(
        "issue.delete",
        SCOPE,
        autonomy_mode=AutonomyMode.AUTONOMOUS,
        effect=ToolEffect.DESTRUCTIVE,
    )
    external = evaluate_action(
        "issue.comment",
        SCOPE,
        autonomy_mode=AutonomyMode.AUTONOMOUS,
        effect=ToolEffect.EXTERNAL,
    )
    policy = ScopePolicy(
        tool_permissions={"delete": ForgeToolPermission.ALLOW},
        denied_tools={"delete"},
        denied_adapters={"blocked"},
    )
    denied_tool = evaluate_action(
        "issue.delete",
        SCOPE,
        autonomy_mode=AutonomyMode.AUTONOMOUS,
        effect=ToolEffect.DESTRUCTIVE,
        tool="delete",
        policy=policy,
    )
    denied_adapter = evaluate_action(
        "issue.comment",
        SCOPE,
        autonomy_mode=AutonomyMode.AUTONOMOUS,
        adapter_type="blocked",
        policy=policy,
    )

    assert destructive.allowed and destructive.requires_approval
    assert external.allowed and not external.requires_approval
    assert not denied_tool.allowed
    assert not denied_adapter.allowed


def test_explicit_allow_sets_relax_assisted_approval() -> None:
    policy = ScopePolicy(allowed_tools={"comment"}, allowed_adapters={"slack"})
    by_tool = evaluate_action(
        "issue.comment",
        SCOPE,
        autonomy_mode=AutonomyMode.ASSISTED,
        effect=ToolEffect.EXTERNAL,
        tool="comment",
        policy=policy,
    )
    by_adapter = evaluate_action(
        "issue.comment",
        SCOPE,
        autonomy_mode=AutonomyMode.ASSISTED,
        effect=ToolEffect.EXTERNAL,
        adapter_type="slack",
        policy=policy,
    )

    assert by_tool.allowed and not by_tool.requires_approval
    assert by_adapter.allowed and not by_adapter.requires_approval
