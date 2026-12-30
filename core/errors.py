"""Stable, user-facing exceptions for the finance service."""


class FinanceError(Exception):
    """Base class for errors callers may present to a user."""


class InvalidInput(FinanceError):
    pass


class RecordNotFound(FinanceError):
    pass


class OwnershipViolation(RecordNotFound):
    """A requested mutation or filter targets an inaccessible identifier."""


class DuplicateRecord(FinanceError):
    pass


class InvalidAccountReference(InvalidInput):
    pass


class StaleRevision(FinanceError):
    pass


class DatabaseIntegrityError(FinanceError):
    pass


class DatabaseContention(FinanceError):
    pass


class DatabaseUnavailable(FinanceError):
    pass
