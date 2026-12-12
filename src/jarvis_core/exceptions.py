class CoreError(RuntimeError):
    """Base error shared by coordinating services and adapter implementations."""


class AdapterCapabilityError(CoreError):
    """An adapter does not implement a requested optional capability."""


class AdapterNotFoundError(CoreError):
    """No adapter is registered for the requested adapter type."""


class ConfigurationError(CoreError):
    """Configuration is missing or invalid."""


class ValidationError(CoreError):
    """Input failed validation."""


class ToolNotFoundError(CoreError):
    """No tool is registered under the requested name."""


class WorkflowNotFoundError(CoreError):
    """No workflow is registered under the requested key."""


class KnowledgeError(CoreError):
    """A knowledge provider failed to satisfy a request."""
