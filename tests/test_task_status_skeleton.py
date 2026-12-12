"""One skeleton, two ends: teams.TaskStatus and domain.TaskStatus both
subclass jarvis_core.task_status.TaskStatus with their own values."""

from __future__ import annotations

from enum import StrEnum

from jarvis_core.domain import TaskStatus as WorkflowTaskStatus
from jarvis_core.task_status import TaskStatus as TaskStatusSkeleton
from jarvis_core.teams import TaskStatus as TeamTaskStatus


def test_skeleton_has_no_members() -> None:
    assert list(TaskStatusSkeleton) == []


def test_both_ends_subclass_the_skeleton() -> None:
    assert issubclass(TeamTaskStatus, TaskStatusSkeleton)
    assert issubclass(WorkflowTaskStatus, TaskStatusSkeleton)
    assert issubclass(TeamTaskStatus, StrEnum)
    assert issubclass(WorkflowTaskStatus, StrEnum)


def test_values_are_per_service_and_unchanged() -> None:
    # Receiver/team end (lowercase, pre-existing published values).
    assert TeamTaskStatus.PENDING.value == "pending"
    assert TeamTaskStatus.COMPLETED.value == "completed"
    # Service/workflow end (uppercase, persisted by the coordinating service).
    assert WorkflowTaskStatus.RECEIVED.value == "RECEIVED"
    assert WorkflowTaskStatus.EXECUTING.value == "EXECUTING"
    assert WorkflowTaskStatus.COMPLETED.value == "COMPLETED"


def test_is_terminal_per_service() -> None:
    assert TeamTaskStatus.COMPLETED.is_terminal is True
    assert TeamTaskStatus.RUNNING.is_terminal is False
    assert WorkflowTaskStatus.COMPLETED.is_terminal is True
    assert WorkflowTaskStatus.NEEDS_HUMAN_REVIEW.is_terminal is True
    assert WorkflowTaskStatus.EXECUTING.is_terminal is False
    assert WorkflowTaskStatus.BLOCKED.is_terminal is False


def test_new_service_can_define_its_own_values() -> None:
    class DeployTaskStatus(TaskStatusSkeleton):
        RECEIVED = "RECEIVED"
        RUNNING = "RUNNING"
        COMPLETED = "COMPLETED"
        FAILED = "FAILED"

    DeployTaskStatus.TERMINAL = frozenset({"COMPLETED", "FAILED"})  # type: ignore[attr-defined]
    assert DeployTaskStatus.COMPLETED.is_terminal is True
    assert DeployTaskStatus.RUNNING.is_terminal is False
    assert DeployTaskStatus("RUNNING") is DeployTaskStatus.RUNNING
