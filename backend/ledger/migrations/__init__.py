"""Versioned schema migrations: numbered SQL files, each applied once and in order."""

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from psycopg import Connection

logger = logging.getLogger(__name__)

_DIRECTORY = Path(__file__).parent
_MIGRATION_FILE = re.compile(r"(\d{4})_[a-z0-9_]+\.sql")
_LEGACY_BASELINE = _DIRECTORY / "legacy_baseline.sql"


@dataclass(frozen=True, order=True)
class Migration:
    version: int
    name: str
    path: Path


def available() -> list[Migration]:
    """Return the migration files, checking they are numbered 0001, 0002, ... without gaps."""
    found = sorted(
        Migration(int(match[1]), path.stem, path)
        for path in _DIRECTORY.glob("*.sql")
        if (match := _MIGRATION_FILE.fullmatch(path.name))
    )
    if [migration.version for migration in found] != list(range(1, len(found) + 1)):
        raise RuntimeError("Migration files must be numbered 0001, 0002, ... without gaps.")
    return found


def migrate(connection: Connection) -> list[str]:
    """Apply the pending migrations in the caller's transaction and return their names.

    A database created before versioned migrations has the ledger tables but no recorded
    versions. It gets legacy_baseline.sql, which adds what 0001 has without dropping anything,
    and 0001 is recorded as applied instead of being run. Hold a lock that serialises callers.
    """
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version integer PRIMARY KEY,
            name text NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    applied = {
        row["version"]
        for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
    }
    migrations = available()
    if not applied and _has_ledger_tables(connection):
        connection.execute(_LEGACY_BASELINE.read_text(), prepare=False)
        _record(connection, migrations[0])
        applied.add(migrations[0].version)
        logger.info("Recorded the existing schema as migration %s.", migrations[0].name)

    names = []
    for migration in migrations:
        if migration.version not in applied:
            connection.execute(migration.path.read_text(), prepare=False)
            _record(connection, migration)
            names.append(migration.name)
    if names:
        logger.info("Applied migrations: %s.", ", ".join(names))
    return names


def _has_ledger_tables(connection: Connection) -> bool:
    row = connection.execute(
        "SELECT to_regclass(format('%I.documents', current_schema())) IS NOT NULL AS found"
    ).fetchone()
    return row["found"]


def _record(connection: Connection, migration: Migration) -> None:
    connection.execute(
        "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)",
        (migration.version, migration.name),
    )
