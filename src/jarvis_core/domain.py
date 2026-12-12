"""Forge domain enums and models (formerly the ``forge_core`` package).

Flat in jarvis_core by design: these are the shared contracts for the
Forge service family (git-workflow tasks, platform connections, bots,
conversations, knowledge). Opt-in submodule — importing it requires
``pydantic`` and Python >= 3.11 (``StrEnum``/``datetime.UTC`` shims below
keep 3.10 imports working where feasible), and it is intentionally not
imported by ``jarvis_core/__init__`` eagerly so the core package stays
dependency-free for other consumers. The forge workflow task enum is
``TaskStatus`` (distinct from ``jarvis_core.TaskStatus``, the teams
lifecycle), and the tenant-isolation model is ``ForgeScope`` (distinct
from ``jarvis_core.Scope``, the file-scope enum).
"""

from __future__ import annotations

try:
    from enum import StrEnum
except ImportError:  # Python 3.10
    from enum import Enum as _Enum

    class StrEnum(str, _Enum):  # type: ignore[no-redef]
        """Minimal StrEnum shim for Python 3.10."""


try:
    from datetime import UTC
except ImportError:  # Python 3.10
    from datetime import timezone as _timezone

    UTC = _timezone.utc  # type: ignore[assignment]

from datetime import datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from jarvis_core.task_status import TaskStatus as _TaskStatusSkeleton


class Provider(StrEnum):
    """Legacy SCM provider keys, retained for GitHub/GitLab compatibility."""

    GITHUB = "github"
    GITLAB = "gitlab"
    GENERIC_GIT = "generic_git"


class AdapterKind(StrEnum):
    SCM = "scm"
    MESSAGING = "messaging"
    ASSISTANT = "assistant"
    SUPPORT = "support"
    CUSTOM = "custom"


class WorkflowKey(StrEnum):
    ENGINEERING_CODING = "engineering.coding"
    CONVERSATION_ASSISTANT = "conversation.assistant"
    SUPPORT_TICKET = "support.ticket"


class ToolEffect(StrEnum):
    READ = "read"
    WRITE = "write"
    EXTERNAL = "external"
    DESTRUCTIVE = "destructive"


class KnowledgeProviderKind(StrEnum):
    STATIC = "static"
    DATABASE = "database"
    HTTP = "http"
    VECTOR = "vector"


class ConnectionStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    ERROR = "error"


class TaskStatus(_TaskStatusSkeleton):
    """Git-workflow lifecycle (service end) over the shared skeleton."""

    RECEIVED = "RECEIVED"
    VALIDATING = "VALIDATING"
    QUEUED = "QUEUED"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    TESTING = "TESTING"
    REVIEWING = "REVIEWING"
    PUBLISHING = "PUBLISHING"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"


# Terminal member names for the shared skeleton (assigned post-creation;
# see jarvis_core.task_status).
TaskStatus.TERMINAL = frozenset(  # type: ignore[attr-defined]
    {"COMPLETED", "FAILED", "CANCELLED", "REJECTED", "TIMED_OUT", "NEEDS_HUMAN_REVIEW"}
)


class TaskType(StrEnum):
    BUG_FIX = "bug_fix"
    FEATURE = "feature_implementation"
    REFACTORING = "refactoring"
    TEST_ADDITION = "test_addition"
    DOCUMENTATION = "documentation"
    CODE_REVIEW = "code_review"
    INVESTIGATION = "investigation"
    MAINTENANCE = "maintenance"
    CONVERSATION = "conversation"
    SUPPORT_TICKET = "support_ticket"


class AutonomyMode(StrEnum):
    OBSERVE = "observe"
    SUGGEST = "suggest"
    ASSISTED = "assisted"
    AUTONOMOUS = "autonomous"


class WorkItemType(StrEnum):
    ISSUE = "issue"
    TASK = "task"
    BUG = "bug"
    MERGE_REQUEST = "merge_request"
    PULL_REQUEST = "pull_request"


class WorkItemState(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    MERGED = "merged"
    UNKNOWN = "unknown"


class ReviewRequestState(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    MERGED = "merged"
    DRAFT = "draft"


class EventType(StrEnum):
    WORK_ITEM_CREATED = "work_item.created"
    WORK_ITEM_UPDATED = "work_item.updated"
    WORK_ITEM_ASSIGNED = "work_item.assigned"
    WORK_ITEM_COMMENTED = "work_item.commented"
    REVIEW_REQUEST_CREATED = "review_request.created"
    REVIEW_REQUEST_UPDATED = "review_request.updated"
    REVIEW_REQUEST_REVIEWED = "review_request.reviewed"
    PIPELINE_COMPLETED = "pipeline.completed"
    REPOSITORY_UPDATED = "repository.updated"
    MANUAL_TASK_CREATED = "manual.task.created"
    MESSAGE_RECEIVED = "message.received"
    MESSAGE_SENT = "message.sent"
    CONVERSATION_STARTED = "conversation.started"
    SUPPORT_TICKET_CREATED = "support.ticket.created"


class ExecutionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


class DomainModel(BaseModel):
    model_config = {"extra": "forbid"}


class Organization(DomainModel):
    id: str = Field(default_factory=lambda: new_id("org"))
    name: str
    slug: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class PlatformConnection(DomainModel):
    id: str = Field(default_factory=lambda: new_id("conn"))
    organization_id: str
    provider: Provider
    display_name: str
    base_url: str | None = None
    status: ConnectionStatus = ConnectionStatus.ACTIVE
    configuration: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Repository(DomainModel):
    id: str = Field(default_factory=lambda: new_id("repo"))
    organization_id: str
    connection_id: str
    provider: Provider
    external_id: str
    owner: str
    name: str
    clone_url: str
    default_branch: str = "main"
    private: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
    last_synced_at: datetime | None = None


class WorkItem(DomainModel):
    id: str = Field(default_factory=lambda: new_id("work"))
    external_id: str
    provider: Provider
    repository_id: str
    type: WorkItemType
    title: str
    description: str = ""
    state: WorkItemState = WorkItemState.OPEN
    labels: list[str] = Field(default_factory=list)
    author: str | None = None
    url: str | None = None


class ReviewRequest(DomainModel):
    id: str = Field(default_factory=lambda: new_id("rev"))
    external_id: str | None = None
    provider: Provider
    repository_id: str
    source_branch: str
    target_branch: str
    title: str
    description: str = ""
    state: ReviewRequestState = ReviewRequestState.OPEN
    url: str | None = None


class ReviewSubmission(DomainModel):
    provider: Provider
    repository_id: str
    pull_request_external_id: str
    body: str = ""
    event: str = "COMMENT"
    commit_id: str | None = None


class PlatformEvent(DomainModel):
    id: str = Field(default_factory=lambda: new_id("evt"))
    provider: Provider
    connection_id: str
    event_type: EventType
    external_event_id: str
    repository_id: str | None = None
    work_item_id: str | None = None
    received_at: datetime = Field(default_factory=utcnow)
    payload: dict[str, Any] = Field(default_factory=dict)


class Task(DomainModel):
    id: str = Field(default_factory=lambda: new_id("task"))
    organization_id: str
    repository_id: str | None = None
    source: str = "manual"
    source_external_id: str | None = None
    title: str
    description: str = ""
    task_type: TaskType = TaskType.BUG_FIX
    status: TaskStatus = TaskStatus.RECEIVED
    autonomy_mode: AutonomyMode = AutonomyMode.ASSISTED
    priority: int = 0
    created_by: str | None = None
    adapter_type: str | None = None
    bot_id: str | None = None
    workflow_key: WorkflowKey = WorkflowKey.ENGINEERING_CODING
    conversation_id: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Execution(DomainModel):
    id: str = Field(default_factory=lambda: new_id("exec"))
    task_id: str
    execution_number: int = 1
    status: ExecutionStatus = ExecutionStatus.PENDING
    workspace_reference: str | None = None
    model_configuration: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_summary: str | None = None


class AuditLog(DomainModel):
    id: str = Field(default_factory=lambda: new_id("audit"))
    organization_id: str
    actor_type: str
    actor_id: str | None
    action: str
    resource_type: str
    resource_id: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


class Policy(DomainModel):
    id: str = Field(default_factory=lambda: new_id("policy"))
    organization_id: str
    policy_type: str = "autonomy"
    configuration: dict[str, Any] = Field(default_factory=dict)
    version: int = 1
    updated_at: datetime = Field(default_factory=utcnow)


class Approval(DomainModel):
    id: str = Field(default_factory=lambda: new_id("appr"))
    task_id: str
    requested_action: str
    requested_by_agent: str
    approved_by: str | None = None
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None


class ForgeScope(DomainModel):
    """Isolation boundary carried by every non-SCM interaction."""

    organization_id: str
    workspace_id: str | None = None
    bot_id: str | None = None
    conversation_id: str | None = None
    principal_id: str | None = None

    def key(self) -> str:
        return ":".join(
            part or "-"
            for part in (
                self.organization_id,
                self.workspace_id,
                self.bot_id,
                self.conversation_id,
                self.principal_id,
            )
        )

    def memory_namespace(self) -> str:
        return f"mem:{self.key()}"


class Workspace(DomainModel):
    id: str = Field(default_factory=lambda: new_id("ws"))
    organization_id: str
    name: str
    slug: str
    configuration: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Bot(DomainModel):
    id: str = Field(default_factory=lambda: new_id("bot"))
    organization_id: str
    workspace_id: str | None = None
    adapter_type: str
    display_name: str
    enabled: bool = True
    configuration: dict[str, Any] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=list)
    knowledge_provider: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def scope(
        self, *, conversation_id: str | None = None, principal_id: str | None = None
    ) -> ForgeScope:
        return ForgeScope(
            organization_id=self.organization_id,
            workspace_id=self.workspace_id,
            bot_id=self.id,
            conversation_id=conversation_id,
            principal_id=principal_id,
        )


class InboundEvent(DomainModel):
    id: str = Field(default_factory=lambda: new_id("inevt"))
    adapter_type: str
    adapter_kind: AdapterKind = AdapterKind.CUSTOM
    connection_id: str | None = None
    bot_id: str | None = None
    scope: ForgeScope
    event_type: str
    external_event_id: str
    principal_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    received_at: datetime = Field(default_factory=utcnow)


class InboundMessage(DomainModel):
    id: str = Field(default_factory=lambda: new_id("inmsg"))
    adapter_type: str
    bot_id: str | None = None
    scope: ForgeScope
    external_message_id: str
    external_conversation_id: str
    principal_id: str
    text: str = ""
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    received_at: datetime = Field(default_factory=utcnow)

    def to_inbound_event(self) -> InboundEvent:
        return InboundEvent(
            adapter_type=self.adapter_type,
            adapter_kind=AdapterKind.MESSAGING,
            bot_id=self.bot_id,
            scope=self.scope,
            event_type=EventType.MESSAGE_RECEIVED.value,
            external_event_id=self.external_message_id,
            principal_id=self.principal_id,
            payload=self.model_dump(mode="json"),
        )


class ChatMessage(DomainModel):
    id: str = Field(default_factory=lambda: new_id("msg"))
    organization_id: str
    conversation_id: str
    bot_id: str
    role: MessageRole
    content: str
    direction: MessageDirection = MessageDirection.INBOUND
    status: MessageStatus = MessageStatus.DELIVERED
    external_message_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


class Conversation(DomainModel):
    id: str = Field(default_factory=lambda: new_id("conv"))
    organization_id: str
    workspace_id: str | None = None
    bot_id: str
    external_conversation_id: str
    principal_id: str
    title: str = ""
    status: str = "open"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def scope(self) -> ForgeScope:
        return ForgeScope(
            organization_id=self.organization_id,
            workspace_id=self.workspace_id,
            bot_id=self.bot_id,
            conversation_id=self.id,
            principal_id=self.principal_id,
        )


class MemoryEntry(DomainModel):
    id: str = Field(default_factory=lambda: new_id("mem"))
    organization_id: str
    scope: ForgeScope
    kind: str = "note"
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


class ToolDescriptor(DomainModel):
    name: str
    description: str = ""
    adapter_type: str | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)
    effect: ToolEffect = ToolEffect.READ
    permission: str = "tool.default"
    requires_approval: bool = False


class WorkflowDescriptor(DomainModel):
    key: WorkflowKey
    description: str = ""
    required_capabilities: list[str] = Field(default_factory=list)
    adapter_kinds: list[AdapterKind] = Field(default_factory=list)


class AdapterDescriptor(DomainModel):
    adapter_type: str
    kind: AdapterKind
    version: str
    capabilities: list[str] = Field(default_factory=list)
    tools: list[ToolDescriptor] = Field(default_factory=list)
    config_schema: dict[str, Any] = Field(default_factory=dict)


class KnowledgeDocument(DomainModel):
    id: str = Field(default_factory=lambda: new_id("doc"))
    namespace: str
    title: str = ""
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    score: float | None = None


class KnowledgeBase(DomainModel):
    id: str = Field(default_factory=lambda: new_id("kb"))
    organization_id: str
    bot_id: str | None = None
    name: str
    provider: KnowledgeProviderKind
    configuration: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ScopedPrincipal(DomainModel):
    scope: ForgeScope
    actor_type: str
    actor_id: str
    role: str
