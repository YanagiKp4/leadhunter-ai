class RepositoryError(Exception):
    """Base error for repository operations."""


class RepositoryConflictError(RepositoryError):
    """An entity with the same tenant-scoped identifier already exists."""


class RepositoryNotFoundError(RepositoryError):
    """A requested tenant-scoped entity does not exist."""


class RepositoryValidationError(RepositoryError):
    """Repository input violates an identifier or aggregate invariant."""
