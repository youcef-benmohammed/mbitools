"""Snapshot files: SQLite databases that hold the metadata of one scan."""

import json
import os
import pwd
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from urllib.parse import quote_from_bytes

from mbitools_storage.records import ROOT_ID, Batch, FileRecord

SCHEMA_VERSION = 1
_ROWS_PER_INSERT = 500
_APPLICATION_ID = 0x4D424953  # "MBIS"

# Names are BLOBs because Linux file names are bytes, not text.
_SCHEMA = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE owners (uid INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE directories (
    id INTEGER PRIMARY KEY,
    parent_id INTEGER,
    name BLOB NOT NULL,
    allocated INTEGER NOT NULL,
    mtime_ns INTEGER,
    uid INTEGER NOT NULL,
    gid INTEGER NOT NULL
);
CREATE TABLE files (
    directory_id INTEGER NOT NULL,
    name BLOB NOT NULL,
    kind TEXT NOT NULL,
    size INTEGER NOT NULL,
    allocated INTEGER NOT NULL,
    mtime_ns INTEGER,
    uid INTEGER NOT NULL,
    gid INTEGER NOT NULL,
    device INTEGER NOT NULL,
    inode INTEGER NOT NULL,
    nlink INTEGER NOT NULL,
    PRIMARY KEY (directory_id, name)
) WITHOUT ROWID;
CREATE TABLE omissions (
    directory_id INTEGER NOT NULL,
    name BLOB,
    reason TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""


class SnapshotError(Exception):
    """A snapshot cannot be created or used."""


def _uri(path: Path, parameters: str) -> str:
    return f"file:{quote_from_bytes(os.fsencode(path.absolute()))}?{parameters}"


def to_signed(value: int) -> int:
    """Map an unsigned 64-bit identifier to the signed range of SQLite."""
    return value - 2**64 if value >= 2**63 else value


def _timestamp(value: int) -> int | None:
    """Drop corrupt timestamps that do not fit in 64 bits."""
    return value if -(2**63) <= value < 2**63 else None


def _file_row(record: FileRecord) -> tuple[object, ...]:
    return (
        *record[:5],
        _timestamp(record.mtime_ns),
        record.uid,
        record.gid,
        to_signed(record.device),
        to_signed(record.inode),
        record.nlink,
    )


class SnapshotWriter:
    """Create a snapshot. It is unusable until :meth:`complete` succeeds."""

    def __init__(self, path: Path) -> None:
        # O_EXCL never overwrites a file, and 0600 keeps paths private.
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC
        os.close(os.open(path, flags, 0o600))
        # No other process uses this new file, so skip SQLite's locks: they are
        # unreliable or unavailable on some shared filesystems. The journal stays in
        # memory because an interrupted snapshot is rejected, never recovered.
        self._db = sqlite3.connect(
            _uri(path, "mode=rw&nolock=1"), uri=True, isolation_level=None
        )
        self._db.execute("PRAGMA journal_mode = MEMORY")
        self._db.execute("PRAGMA temp_store = MEMORY")
        self._db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
        self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._db.executescript(_SCHEMA)
        self._parameter_limit = self._db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
        self._db.execute("BEGIN")

    def add(self, batch: Batch) -> None:
        """Store one batch."""
        self._insert(
            "INSERT INTO directories",
            [(*r[:4], _timestamp(r.mtime_ns), *r[5:]) for r in batch.directories],
        )
        # A listing can repeat a name if the directory is changing.
        self._insert(
            "INSERT OR IGNORE INTO files", [_file_row(record) for record in batch.files]
        )
        self._insert("INSERT INTO omissions", batch.omissions)

    def _insert(self, statement: str, rows: Sequence[tuple[object, ...]]) -> None:
        # Python's sqlite3 releases and retakes the global interpreter lock for each
        # statement, which stalls the scanning threads. Insert many rows at a time.
        if not rows:
            return
        columns = len(rows[0])
        size = min(_ROWS_PER_INSERT, self._parameter_limit // columns)
        row = f"({', '.join('?' * columns)})"
        for start in range(0, len(rows), size):
            chunk = rows[start : start + size]
            self._db.execute(
                f"{statement} VALUES {', '.join([row] * len(chunk))}",
                [value for values in chunk for value in values],
            )

    def complete(
        self, metadata: Mapping[str, object], owner_name: Callable[[int], str | None]
    ) -> None:
        """Store the scan description and mark the snapshot as usable."""
        # Resolve names now: the summary may be read on another machine.
        uids = self._db.execute(
            "SELECT uid FROM files UNION SELECT uid FROM directories"
        )
        self._db.executemany(
            "INSERT INTO owners VALUES (?, ?)",
            [(uid, owner_name(uid)) for (uid,) in uids.fetchall()],
        )
        self._db.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [(k, json.dumps(v)) for k, v in {**metadata, "complete": True}.items()],
        )
        self._db.execute("COMMIT")

    def close(self) -> None:
        """Release the file."""
        self._db.close()


def user_name(uid: int) -> str | None:
    """Return the name of a user of this machine."""
    try:
        return pwd.getpwuid(uid).pw_name
    except (KeyError, OverflowError):
        return None


def write_snapshot(
    path: Path,
    source: Iterable[Batch],
    describe: Callable[[], Mapping[str, object]],
    owner_name: Callable[[int], str | None] = user_name,
) -> None:
    """Write every batch to a new snapshot, then call ``describe`` for its metadata."""
    writer = SnapshotWriter(path)
    try:
        for batch in source:
            writer.add(batch)
        writer.complete(describe(), owner_name)
    finally:
        writer.close()


def open_snapshot(path: Path) -> sqlite3.Connection:
    """Open a complete snapshot for reading."""
    if not path.is_file():
        raise SnapshotError("the snapshot does not exist or is not a file")
    db = sqlite3.connect(_uri(path, "mode=ro&immutable=1"), uri=True)
    try:
        db.execute("PRAGMA temp_store = MEMORY")
        db.execute("PRAGMA trusted_schema = OFF")  # It may come from someone else.
        if db.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION_ID:
            raise SnapshotError("not an MBITools Storage snapshot")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise SnapshotError(
                f"snapshot format {version} is not supported "
                f"(expected {SCHEMA_VERSION})"
            )
        if "complete" not in read_metadata(db):
            raise SnapshotError(
                "the scan did not finish, so its totals are unusable; remove this "
                "snapshot and scan again"
            )
    except (sqlite3.DatabaseError, ValueError) as error:
        db.close()
        raise SnapshotError(f"cannot read snapshot: {error}") from error
    except SnapshotError:
        db.close()
        raise
    return db


def read_metadata(db: sqlite3.Connection) -> dict[str, object]:
    """Return the scan description."""
    return {k: json.loads(v) for k, v in db.execute("SELECT key, value FROM metadata")}


def check_structure(db: sqlite3.Connection) -> None:
    """Reject damaged or crafted contents before they are analysed."""
    wrong_values = """
        SELECT EXISTS (
            SELECT 1 FROM files
            WHERE typeof(name) <> 'blob' OR kind NOT IN ('file', 'symlink', 'other')
            OR typeof(size) <> 'integer' OR size < 0
            OR typeof(allocated) <> 'integer' OR allocated < 0
            OR typeof(mtime_ns) NOT IN ('integer', 'null')
            OR typeof(uid) <> 'integer' OR typeof(nlink) <> 'integer'
            OR typeof(device) <> 'integer' OR typeof(inode) <> 'integer'
        ) OR EXISTS (
            SELECT 1 FROM directories
            WHERE typeof(name) <> 'blob' OR typeof(uid) <> 'integer'
            OR typeof(allocated) <> 'integer' OR allocated < 0
        ) OR EXISTS (
            SELECT 1 FROM omissions WHERE typeof(name) NOT IN ('blob', 'null')
            OR reason NOT IN ('error', 'boundary', 'excluded')
        ) OR EXISTS (SELECT 1 FROM owners WHERE typeof(uid) <> 'integer')
    """
    if db.execute(wrong_values).fetchone()[0]:
        raise SnapshotError("the snapshot is damaged: it holds invalid values")
    invalid = """
        SELECT EXISTS (
            SELECT 1 FROM directories AS child
            LEFT JOIN directories AS parent ON parent.id = child.parent_id
            WHERE child.id <> :root AND (parent.id IS NULL OR parent.id >= child.id)
        ) OR EXISTS (
            SELECT directory_id FROM files
            UNION SELECT directory_id FROM omissions
            EXCEPT SELECT id FROM directories
        ) OR NOT EXISTS (
            SELECT 1 FROM directories WHERE id = :root AND parent_id IS NULL
        )
    """
    if db.execute(invalid, {"root": ROOT_ID}).fetchone()[0]:
        raise SnapshotError("the snapshot is damaged: its directory tree is invalid")
