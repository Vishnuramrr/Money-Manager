"""Consistent ledger-only backups. No Chroma/model files or automatic restore."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from time import monotonic
from threading import Lock
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from core.errors import InvalidInput, DatabaseContention

MAX_BYTES = 64 * 1024 * 1024
_BACKUP_LOCK = Lock()


def _schema(db):
    return db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name").fetchall()


def _check(db):
    db.execute("PRAGMA trusted_schema=OFF")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise InvalidInput("The backup did not pass SQLite integrity checks.")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise InvalidInput("The backup has invalid financial references.")


def _progress():
    deadline = monotonic() + 10
    def check(status, remaining, total):
        if monotonic() > deadline:
            raise InvalidInput("Backup timed out. Stop other database activity and try again.")
    return check


def create_backup(path):
    if not _BACKUP_LOCK.acquire(blocking=False):
        raise DatabaseContention("Another ledger backup is in progress. Try again shortly.")
    try:
        return _create_backup(path)
    finally:
        _BACKUP_LOCK.release()


def _create_backup(path):
    path = Path(path).resolve()
    if path.stat().st_size > MAX_BYTES:
        raise InvalidInput("Use the documented offline backup procedure for ledgers larger than 64 MB.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as source, closing(sqlite3.connect(":memory:")) as target:
        if source.execute("PRAGMA page_count").fetchone()[0] * source.execute("PRAGMA page_size").fetchone()[0] > MAX_BYTES:
            raise InvalidInput("Use the offline backup procedure for this ledger size.")
        source.backup(target, pages=128, progress=_progress(), sleep=0.05)
        _check(target)
        data = target.serialize()
    manifest = {"format": "smart-finance-ledger-v1", "created_utc": datetime.now(timezone.utc).isoformat(),
                "ledger_sha256": sha256(data).hexdigest(), "ledger_bytes": len(data)}
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("ledger.sqlite3", data)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    payload = output.getvalue()
    validate_backup(payload)
    return payload


def validate_backup(payload, expected_path=None):
    """Read only named ZIP members in memory; never extract untrusted paths or execute their SQL."""
    if len(payload) > MAX_BYTES + 65536:
        raise InvalidInput("Backup exceeds the 64 MB limit.")
    try:
        with ZipFile(BytesIO(payload)) as archive:
            if sorted(archive.namelist()) != ["ledger.sqlite3", "manifest.json"]:
                raise InvalidInput("Select a Smart Finance ledger backup ZIP with its manifest.")
            if archive.getinfo("ledger.sqlite3").file_size > MAX_BYTES or archive.getinfo("manifest.json").file_size > 4096:
                raise InvalidInput("Backup exceeds the size limit.")
            data = archive.read("ledger.sqlite3")
            manifest = json.loads(archive.read("manifest.json"))
        if (not isinstance(manifest, dict) or manifest.get("format") != "smart-finance-ledger-v1"
                or manifest.get("ledger_bytes") != len(data) or manifest.get("ledger_sha256") != sha256(data).hexdigest()):
            raise InvalidInput("The backup manifest or SHA-256 verification failed.")
        with closing(sqlite3.connect(":memory:")) as source:
            source.deserialize(data)
            _check(source)
            if expected_path is not None:
                with closing(sqlite3.connect(Path(expected_path).resolve().as_uri() + "?mode=ro", uri=True)) as current:
                    if _schema(source) != _schema(current):
                        raise InvalidInput("Backup schema differs from this installed ledger. Restore was refused.")
        return data, manifest
    except (BadZipFile, ValueError, KeyError, sqlite3.Error, RuntimeError, UnicodeError, TypeError) as error:
        raise InvalidInput("The backup is invalid or damaged; no data was restored.") from error
