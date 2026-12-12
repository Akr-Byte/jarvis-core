"""The single task-status skeleton shared by every Jarvis-ecosystem service.

Services do not invent their own status *framework* — they subclass
``TaskStatus`` and define only their own member values (their lifecycle),
each concrete enum named ``TaskStatus`` in its owning module:

- Receiver/team end: ``jarvis_core.teams.TaskStatus``
  (PENDING / READY / RUNNING / BLOCKED / COMPLETED / FAILED / CANCELLED),
  the in-memory team-board lifecycle coordinated by Jarvis.
- Service/workflow end: ``jarvis_core.domain.TaskStatus``
  (RECEIVED / VALIDATING / QUEUED / PLANNING / AWAITING_APPROVAL /
  EXECUTING / TESTING / REVIEWING / PUBLISHING / COMPLETED / ...),
  the persisted workflow lifecycle executed by a coordinating service.
  (Also reachable top-level as ``jarvis_core.WorkflowTaskStatus`` alias.)

The skeleton itself declares **no members** (Python forbids extending an
Enum that has members) and carries only the shared behaviour: each service
assigns ``TERMINAL`` (member *names* ending its lifecycle) after its class
definition, and ``is_terminal`` does the rest. Value strings stay
per-service (teams are lowercase, service workflows are uppercase/persisted) because
they are wire/storage contracts of the owning service — unifying the
values would be a breaking change for both, while the skeleton unifies
the *shape*.

Stdlib-only by design: ``jarvis_core.teams`` imports this module eagerly,
so it must never pull third-party dependencies into the core import path.
"""

from __future__ import annotations

try:
    from enum import StrEnum
except ImportError:  # Python 3.10 (jarvis-core supports 3.10+)
    from enum import Enum as _Enum

    class StrEnum(str, _Enum):  # type: ignore[no-redef]
        """Minimal StrEnum shim for Python 3.10."""


class TaskStatus(StrEnum):
    """Skeleton task lifecycle. Subclass it; do not instantiate directly.

    Example (a new service end)::

        class DeployTaskStatus(TaskStatus):
            RECEIVED = "RECEIVED"
            RUNNING = "RUNNING"
            COMPLETED = "COMPLETED"
            FAILED = "FAILED"

        DeployTaskStatus.TERMINAL = frozenset({"COMPLETED", "FAILED"})

    ``TERMINAL`` is assigned after class creation (not as a ``ClassVar``
    in the class body): Enum member detection does not reliably honour
    ``ClassVar`` annotations under ``from __future__ import annotations``.
    """

    @property
    def is_terminal(self) -> bool:
        """True when this status ends the lifecycle for its service."""
        terminal: frozenset[str] = getattr(type(self), "TERMINAL", frozenset())
        return self.name in terminal
