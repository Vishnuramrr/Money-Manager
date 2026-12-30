"""Open guarded connections and bind operations to the local profile."""

from contextlib import contextmanager

from .connection import connect


class ProfileUnavailable(LookupError):
    """The initialized local profile could not be resolved safely."""


class UserRepository:
    def __init__(self, connection, profile):
        self._connection = connection
        self._profile = dict(profile)

    @property
    def profile(self):
        return self._profile.copy()

    def run(self, operation, *args, **kwargs):
        return operation(self._connection, self._profile["id"], *args, **kwargs)


@contextmanager
def for_default_profile(path, *, snapshot=False):
    with connect(path) as connection:
        if snapshot:
            connection.execute("BEGIN")
        # Initialization seeds the first profile. Never fall back to another owner's records.
        profile = connection.execute("SELECT * FROM users ORDER BY id LIMIT 1").fetchone()
        if profile is None or profile["display_name"] != "My Finance" or profile["archived_at"] is not None:
            raise ProfileUnavailable("The default My Finance profile is unavailable.")
        yield UserRepository(connection, profile)
