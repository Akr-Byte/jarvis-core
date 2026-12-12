"""Policy contracts for scope-aware autonomy decisions.

Opt-in submodule (see ``jarvis_core.domain`` docstring); not imported by
``jarvis_core/__init__`` eagerly. The tool-permission enum is
``ForgeToolPermission`` (distinct from ``jarvis_core.ToolPermission``,
the MCP permission dataclass).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from jarvis_core.domain import AutonomyMode, ForgeScope, StrEnum, ToolEffect


class ForgeToolPermission(StrEnum):
    """Explicit permission recorded for an individual tool."""

    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


@dataclass(frozen=True)
class ScopePolicy:
    """Tenant policy overrides for tools and adapters.

    Deny entries always win. Allow entries relax approval requirements in
    assisted/autonomous modes; they never override the observe/suggest hard
    stops on non-read actions.
    """

    tool_permissions: dict[str, ForgeToolPermission] = field(default_factory=dict)
    allowed_tools: set[str] = field(default_factory=set)
    denied_tools: set[str] = field(default_factory=set)
    allowed_adapters: set[str] = field(default_factory=set)
    denied_adapters: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    requires_approval: bool
    reason: str


def _publication(action: str) -> bool:
    lowered = action.lower()
    return "publish" in lowered or lowered.endswith((".send", ".post"))


def evaluate_action(
    action: str,
    scope: ForgeScope,
    *,
    autonomy_mode: AutonomyMode,
    effect: ToolEffect = ToolEffect.READ,
    tool: str | None = None,
    adapter_type: str | None = None,
    policy: ScopePolicy | None = None,
) -> PolicyDecision:
    """Evaluate one proposed action against the effective autonomy policy.

    ``scope`` is part of the contract so callers can pass their isolation
    boundary uniformly; scope-specific overrides can be layered into
    ``policy`` without changing call sites.
    """
    del scope
    effective = policy or ScopePolicy()
    explicit = effective.tool_permissions.get(tool) if tool else None
    explicitly_allowed = (
        explicit is ForgeToolPermission.ALLOW
        or (tool is not None and tool in effective.allowed_tools)
        or (adapter_type is not None and adapter_type in effective.allowed_adapters)
    )

    if tool is not None and tool in effective.denied_tools:
        return PolicyDecision(False, False, f"tool '{tool}' is explicitly denied")
    if explicit is ForgeToolPermission.DENY:
        return PolicyDecision(False, False, f"tool '{tool}' is explicitly denied")
    if adapter_type is not None and adapter_type in effective.denied_adapters:
        return PolicyDecision(
            False, False, f"adapter '{adapter_type}' is explicitly denied"
        )

    if autonomy_mode is AutonomyMode.OBSERVE:
        if effect is not ToolEffect.READ:
            return PolicyDecision(
                False, False, f"observe mode denies {effect.value} actions"
            )
        if _publication(action):
            return PolicyDecision(
                False, False, "observe mode denies publishing actions"
            )
    if autonomy_mode is AutonomyMode.SUGGEST:
        if effect is not ToolEffect.READ:
            return PolicyDecision(
                False, False, f"suggest mode denies {effect.value} actions"
            )
        if _publication(action):
            return PolicyDecision(False, False, "suggest mode never publishes")

    if explicit is ForgeToolPermission.REQUIRE_APPROVAL:
        return PolicyDecision(True, True, f"tool '{tool}' requires approval by policy")

    if effect is ToolEffect.DESTRUCTIVE:
        if autonomy_mode is AutonomyMode.AUTONOMOUS and explicitly_allowed:
            return PolicyDecision(
                True, False, "destructive action explicitly allowed by policy"
            )
        return PolicyDecision(True, True, "destructive actions require approval")

    if effect is ToolEffect.EXTERNAL:
        if autonomy_mode is AutonomyMode.ASSISTED and not explicitly_allowed:
            return PolicyDecision(
                True, True, "external actions require approval in assisted mode"
            )
        return PolicyDecision(True, False, f"{effect.value} action is allowed")

    return PolicyDecision(True, False, f"{effect.value} action is allowed")
