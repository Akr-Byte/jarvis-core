class ForgeCoreError(RuntimeError):
    """Base error shared by Forge and adapter services."""


class AdapterCapabilityError(ForgeCoreError):
    """An adapter does not implement a requested optional capability."""


class AdapterNotFoundError(ForgeCoreError):
    """No adapter is registered for the requested adapter type."""


class ConfigurationError(ForgeCoreError):
    """Configuration is missing or invalid."""


class ValidationError(ForgeCoreError):
    """Input failed validation."""


class ToolNotFoundError(ForgeCoreError):
    """No tool is registered under the requested name."""


class WorkflowNotFoundError(ForgeCoreError):
    """No workflow is registered under the requested key."""


class KnowledgeError(ForgeCoreError):
    """A knowledge provider failed to satisfy a request."""
