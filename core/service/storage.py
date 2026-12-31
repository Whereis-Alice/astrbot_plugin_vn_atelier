"""Private plugin database. Each operation owns one connection and one transaction."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")

_DDL = """
CREATE TABLE IF NOT EXISTS device(
    owner TEXT PRIMARY KEY, digest TEXT UNIQUE, label TEXT, created INTEGER,
    synced INTEGER DEFAULT 0, seq INTEGER DEFAULT 0, count INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS games(
    owner TEXT, local TEXT, title TEXT, vndb TEXT, bgm TEXT,
    manual TEXT, seconds INTEGER, peak INTEGER, plays INTEGER, last INTEGER,
    completion TEXT, present INTEGER, updated INTEGER, PRIMARY KEY(owner,local)
);
CREATE TABLE IF NOT EXISTS catalog_links(
    owner TEXT, bgm TEXT, vndb TEXT, checked INTEGER, PRIMARY KEY(owner,bgm)
);
CREATE TABLE IF NOT EXISTS playdays(
    owner TEXT, local TEXT, day TEXT, seconds INTEGER, PRIMARY KEY(owner,day,local)
);
CREATE TABLE IF NOT EXISTS shelf(
    owner TEXT, ref TEXT, title TEXT, status TEXT, updated INTEGER,
    PRIMARY KEY(owner,ref)
);
CREATE TABLE IF NOT EXISTS favorite(
    owner TEXT, ref TEXT, title TEXT, kind TEXT, added REAL, PRIMARY KEY(owner,ref)
);
CREATE TABLE IF NOT EXISTS imported(owner TEXT PRIMARY KEY, amount INTEGER);
CREATE TABLE IF NOT EXISTS watches(
    owner TEXT, target TEXT, ref TEXT, title TEXT, rule TEXT, baseline TEXT,
    muted INTEGER DEFAULT 0, checked INTEGER DEFAULT 0, PRIMARY KEY(owner,target,ref,rule)
);
CREATE TABLE IF NOT EXISTS policies(target TEXT PRIMARY KEY, policy TEXT);
CREATE TABLE IF NOT EXISTS deliveries(
    day TEXT, target TEXT, section TEXT, state TEXT, started REAL, ready REAL,
    attempted REAL, finished REAL, error TEXT, tries INTEGER DEFAULT 1,
    PRIMARY KEY(day,target,section)
);
CREATE TABLE IF NOT EXISTS translations(
    key TEXT PRIMARY KEY, value TEXT, created INTEGER
);
CREATE TABLE IF NOT EXISTS metrics(
    day TEXT, name TEXT, n INTEGER, PRIMARY KEY(day,name)
);
"""


class Storage:
    """Never hold a transaction across network requests or coroutine yields."""

    def __init__(self, directory: Path):
        self.path = directory / "atelier.sqlite3"
        self._ready = False
        self._lock = asyncio.Lock()

    def _setup(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_DDL)
        self.path.chmod(0o600)

    async def initialize(self) -> None:
        if not self._ready:
            async with self._lock:
                if not self._ready:
                    await asyncio.to_thread(self._setup)
                    self._ready = True

    def _invoke(self, fn: Callable[[sqlite3.Connection], T], write: bool) -> T:
        with closing(sqlite3.connect(self.path, timeout=8)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            return fn(conn)

    async def run(self, fn: Callable[[sqlite3.Connection], T], *, write: bool = False) -> T:
        await self.initialize()
        return await asyncio.to_thread(self._invoke, fn, write)

    async def query(self, sql: str, *args) -> list[dict]:
        return await self.run(lambda db: [dict(r) for r in db.execute(sql, args)])

    async def execute(self, sql: str, *args) -> int:
        return await self.run(lambda db: db.execute(sql, args).rowcount, write=True)

    async def count(self, name: str, amount: int = 1) -> None:
        await self.execute(
            """INSERT INTO metrics VALUES(date('now','localtime'),?,?)
               ON CONFLICT(day,name) DO UPDATE SET n=n+excluded.n""",
            name,
            amount,
        )
