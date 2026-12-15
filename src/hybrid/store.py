"""Artifact index. Only remove files we produced and recorded under a cache key."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from filelock import FileLock

from .accounts import scope
from .base import RUNTIME, Failure, clean, inside, require, settings
from .model import Result


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def key_for(r, name):
    opts = {k: v for k, v in r.options.items() if k != "refresh"}
    if r.operation == "download":
        opts = {k: opts[k] for k in ("quality", "video_only")}
    source = [r.site, r.source.url]
    if name == "youtube-chrome":
        source.append("player-frame-v1")
    if r.site == "local":
        s = Path(r.source.url).stat()
        source.extend([s.st_size, s.st_mtime_ns])
    return digest(["v1.1", r.profile, scope(r.profile, r.site), source, name, r.operation, opts])


class Store:
    def __init__(self, root=None):
        self.root = Path(root or RUNTIME).resolve()
        self.db = self.root / "state.sqlite3"
        self.cache = self.root / "cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.limit = int(settings()["storage"]["quota_mib"]) * 1024**2
        self.ttl = int(settings()["storage"]["retention_days"]) * 86400
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS items(
                key TEXT PRIMARY KEY, profile TEXT,scope TEXT,site TEXT,source TEXT,op TEXT,
                provider TEXT, data TEXT, files TEXT, bytes INTEGER, accessed REAL);
            CREATE INDEX IF NOT EXISTS library_lookup ON items(profile,accessed);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, profile TEXT, state TEXT,
                updated REAL, request TEXT, result TEXT);
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def list(self, profile, query="", limit=20):
        require(type(limit) is int and 1 <= limit <= 100 and isinstance(query, str))
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM items WHERE profile=? AND instr(lower(source||' '||op||' '||provider),lower(?))>0 ORDER BY accessed DESC LIMIT ?",
                (profile, query, limit),
            ).fetchall()
        return [
            dict(
                id=row["key"],
                site=row["site"],
                source=row["source"],
                operation=row["op"],
                provider=row["provider"],
                size=row["bytes"],
                accessed=row["accessed"],
                paths=[str(self.cache / row["key"] / k) for k in json.loads(row["files"])],
            )
            for row in rows
            if row["scope"] == scope(profile, row["site"])
        ]

    def lookup(self, key):
        with self.connect() as db:
            row = db.execute("SELECT * FROM items WHERE key=?", (key,)).fetchone()
            if not row or row["accessed"] < time.time() - self.ttl:
                return
            for n, size in json.loads(row["files"]).items():
                p = inside(self.cache / key / n, self.cache / key)
                if not p.is_file() or p.stat().st_size != size:
                    return
            db.execute("UPDATE items SET accessed=? WHERE key=?", (time.time(), key))
            return Result(**json.loads(row["data"]))

    def lock(self, key, timeout=90):
        require(re.fullmatch("[0-9a-f]{64}", key))
        return FileLock(str(self.cache / (key + ".lock")), timeout=timeout)

    def purge(self, db, row):
        require(re.fullmatch("[0-9a-f]{64}", row["key"]))
        folder = inside(self.cache / row["key"], self.cache)
        require(folder == self.cache / row["key"])
        for n, size in json.loads(row["files"]).items():
            parts = Path(n).parts
            if len(parts) != 2 or not re.fullmatch("[0-9a-f]{32}", parts[0]) or parts[1] in (".", ".."):
                continue
            p = folder / n
            if p.is_symlink() or not p.is_file() or p.stat().st_size != size:
                continue
            if inside(p, self.cache).parent == folder / parts[0]:
                p.unlink()
        db.execute("DELETE FROM items WHERE key=?", (row["key"],))

    def artifact(self, r, adapter):
        from filelock import Timeout

        key = key_for(r, adapter.name)
        with self.lock(key):
            if not r.options["refresh"] and (hit := self.lookup(key)):
                return hit, True
            folder = inside(self.cache / key, self.cache)
            folder.mkdir(exist_ok=True)
            # Each attempt owns a fresh directory. A failed refresh cannot invalidate a previous hit.
            dest = folder / uuid.uuid4().hex
            dest.mkdir()
            saved = False
            try:
                res = adapter.run(r, dest)
                files = {
                    str(p.relative_to(folder)): p.stat().st_size
                    for p in dest.iterdir()
                    if p.is_file() and not p.is_symlink() and inside(p, dest)
                }
                size = sum(files.values())
                if size > self.limit:
                    raise Failure("quota")
                if not size:
                    raise Failure("invalid_response")
                with FileLock(str(self.cache / "budget.lock"), timeout=15), self.connect() as db:
                    rows = db.execute("SELECT * FROM items ORDER BY accessed").fetchall()
                    total = sum(v["bytes"] for v in rows if v["key"] != key)
                    for row in rows:
                        if row["key"] == key:
                            self.purge(db, row)
                        elif total + size > self.limit or row["accessed"] < time.time() - self.ttl:
                            try:
                                with self.lock(row["key"], 0):
                                    self.purge(db, row)
                                    total -= row["bytes"]
                            except (Timeout, PermissionError):
                                continue
                    if total + size > self.limit:
                        raise Failure("quota")
                    db.execute(
                        "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            key,
                            r.profile,
                            scope(r.profile, r.site),
                            r.site,
                            r.source.url,
                            r.operation,
                            adapter.name,
                            json.dumps(clean(vars(res)), ensure_ascii=False),
                            json.dumps(files),
                            size,
                            time.time(),
                        ),
                    )
                saved = True
                return res, False
            finally:
                if not saved:
                    for child in dest.iterdir():
                        if child.is_file() and not child.is_symlink() and inside(child, dest):
                            child.unlink(missing_ok=True)
