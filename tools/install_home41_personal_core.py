"""Install a trusted candidate resource package into HOME-Live's offline data root.

The caller must obtain the expected SHA256 from a trusted release channel.
No network access, game access, or in-place SQLite modification.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import tempfile

SCHEMA = "candidate-v0.5"
VERSION = "4.1.0"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def parse_manifest(path, expected):
    info = json.loads(path.read_text(encoding="utf-8"))
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Expected trusted SHA256 must be lowercase hex")
    if (info.get("schema") != SCHEMA or info.get("gameVersion") != VERSION
            or info.get("sha256") != expected or type(info.get("byteLength")) is not int
            or info["byteLength"] <= 0):
        raise ValueError("Unsupported or mismatched resource manifest")
    return {k: info[k] for k in ("schema", "gameVersion", "sha256", "byteLength")}


def verify(db, info):
    if not db.is_file() or db.stat().st_size != info["byteLength"] or sha256(db) != info["sha256"]:
        raise ValueError("Database size or digest mismatch")
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        audit = conn.execute("SELECT value FROM metadata WHERE key='audit'").fetchone()
        metadata = json.loads(audit[0]) if audit else {}
        if metadata.get("version") != VERSION or metadata.get("schema") != SCHEMA:
            raise ValueError("Database internal metadata mismatch")
        if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")


def atomic_json(path, info):
    fd, tmp = tempfile.mkstemp(prefix=".manifest-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(info, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        pathlib.Path(tmp).unlink(missing_ok=True)


def install(package, data_root, expected):
    info = parse_manifest(package / "manifest.json", expected)
    source = package / (expected + ".sqlite")
    verify(source, info)
    target = data_root / "resources" / "personal"
    target.mkdir(parents=True, exist_ok=True)
    db = target / source.name
    if not db.exists():
        fd, temp = tempfile.mkstemp(prefix=".database-", dir=target)
        os.close(fd)
        temp = pathlib.Path(temp)
        try:
            shutil.copyfile(source, temp)
            verify(temp, info)
            with temp.open("rb+") as stream:
                os.fsync(stream.fileno())
            # Same filesystem, atomic no-clobber link. If concurrent install won, verify it.
            try:
                os.link(temp, db)
            except FileExistsError:
                pass
        finally:
            temp.unlink(missing_ok=True)
    verify(db, info)
    history = target / "versions"
    history.mkdir(exist_ok=True)
    atomic_json(history / (expected + ".json"), info)
    atomic_json(target / "manifest.json", info)
    return info


def activate(data_root, expected):
    target = data_root / "resources" / "personal"
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Invalid trusted SHA256")
    info = parse_manifest(target / "versions" / (expected + ".json"), expected)
    verify(target / (expected + ".sqlite"), info)
    atomic_json(target / "manifest.json", info)
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for action in ("install", "activate"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--data-root", required=True, type=pathlib.Path)
        cmd.add_argument("--expected-sha256", required=True)
        if action == "install":
            cmd.add_argument("--package", required=True, type=pathlib.Path)
    args = parser.parse_args()
    if args.command == "install":
        info = install(args.package, args.data_root, args.expected_sha256)
    else:
        info = activate(args.data_root, args.expected_sha256)
    print(json.dumps(info, sort_keys=True))


if __name__ == "__main__":
    main()
