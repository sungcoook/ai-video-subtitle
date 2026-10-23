"""Shared domain failures with stable legacy import/pickle identities."""

class DomainError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class JobStopped(Exception):
    """Internal cooperative cancellation, never a completed partial result."""


# Existing serialized exceptions resolve through backend.app.store.
DomainError.__module__ = __package__ + '.store'
JobStopped.__module__ = __package__ + '.store'
