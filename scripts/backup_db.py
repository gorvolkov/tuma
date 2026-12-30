#!/usr/bin/env python3

import argparse
import gzip
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone

RETENTION_DAYS = 14


def remove_old_backups(backup_dir: Path) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    removed = 0
    for path in backup_dir.glob("tuma_*.db.gz"):
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        except FileNotFoundError:
            continue
        if modified < cutoff:
            path.unlink()
            removed += 1
    return removed


def backup_database(db_path: Path, backup_dir: Path) -> Path:
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    archive_path = backup_dir / f"tuma_{timestamp}.db.gz"
    dump_fd, dump_name = tempfile.mkstemp(
        prefix=".tuma_", suffix=".db", dir=backup_dir
    )
    os.close(dump_fd)
    dump_path = Path(dump_name)
    archive_tmp = backup_dir / f".{archive_path.name}.{os.getpid()}.tmp"

    try:
        src = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            src.execute("PRAGMA busy_timeout=5000")
            dst = sqlite3.connect(str(dump_path))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()

        with dump_path.open("rb") as raw, gzip.open(archive_tmp, "wb") as compressed:
            shutil.copyfileobj(raw, compressed)
        archive_tmp.replace(archive_path)
    finally:
        dump_path.unlink(missing_ok=True)
        archive_tmp.unlink(missing_ok=True)

    remove_old_backups(backup_dir)
    return archive_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a compressed SQLite backup")
    parser.add_argument(
        "--db",
        type=Path,
        default=Path(os.environ.get("DB_PATH", "/data/tuma.db")),
        help="Path to the SQLite database",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=Path(os.environ.get("BACKUP_DIR", "/opt/tuma/backups")),
        help="Directory for compressed backups",
    )
    args = parser.parse_args()

    try:
        archive = backup_database(args.db, args.backup_dir)
    except (OSError, sqlite3.Error) as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1

    print(f"Backup created: {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
