"""Domain errors that the API maps to HTTP responses."""


class NotFound(LookupError):
    """The requested record does not exist for this user."""


class Conflict(Exception):
    """The change contradicts what the ledger already holds."""
