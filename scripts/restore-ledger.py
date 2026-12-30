"""Offline restore only. Run --help before use; an automatic rollback backup is always retained."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import socket
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.ledger_backup import create_backup, validate_backup, _check, _progress
from core.errors import InvalidInput


def restore(backup, database, backup_directory, *, port=8000):
    # Do not replace a ledger while the local application is serving requests.
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.3):
                raise InvalidInput("Stop the FastAPI backend before restoring the ledger.")
        except (ConnectionError, OSError):
            pass
    backup, database = Path(backup), Path(database)
    if not database.is_file():
        raise InvalidInput("The target ledger must already exist; schema creation is not part of restore.")
    if backup.stat().st_size > 64 * 1024 * 1024 + 65536:
        raise InvalidInput("Backup exceeds the supported size limit.")
    data, manifest = validate_backup(backup.read_bytes(), database)
    directory = Path(backup_directory)
    if not directory.resolve().is_relative_to(Path(__file__).resolve().parents[1] / "backups"):
        raise InvalidInput("Keep rollback backups under D:/Smart-Finance-AI/backups.")
    directory.mkdir(parents=True, exist_ok=True)
    rollback = directory / ("before-restore-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".zip")
    with rollback.open("xb") as output:
        output.write(create_backup(database))
        output.flush()
        os.fsync(output.fileno())
    validate_backup(rollback.read_bytes(), database)
    with closing(sqlite3.connect(":memory:")) as source, closing(sqlite3.connect(database, timeout=3)) as target:
        source.deserialize(data)
        source.backup(target, pages=128, progress=_progress(), sleep=0.05)
        _check(target)
    return rollback, manifest["ledger_sha256"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--database", type=Path, default=Path(__file__).resolve().parents[1] / "database/smart_finance.sqlite3")
    parser.add_argument("--port", type=int, default=8000, help="Backend port to check before offline restore (default 8000)")
    parser.add_argument("--verify-only", action="store_true", help="Verify hash, integrity and matching schema without restoring")
    parser.add_argument("--confirm", choices=["RESTORE"], help="Required to replace the stopped ledger with the backup")
    args = parser.parse_args()
    try:
        if args.backup.stat().st_size > 64 * 1024 * 1024 + 65536:
            raise InvalidInput("Backup exceeds the supported size limit.")
        if args.verify_only:
            _, manifest = validate_backup(args.backup.read_bytes(), args.database)
            print("Verified SHA-256:", manifest["ledger_sha256"])
        elif args.confirm == "RESTORE":
            rollback, digest = restore(args.backup, args.database, Path(__file__).resolve().parents[1] / "backups", port=args.port)
            print("Restored verified ledger. Retained rollback:", rollback)
            print("Source SHA-256:", digest)
        else:
            parser.error("Use --verify-only first, or --confirm RESTORE after stopping the backend.")
    except (InvalidInput, OSError, sqlite3.Error) as error:
        print("Restore stopped:", error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
