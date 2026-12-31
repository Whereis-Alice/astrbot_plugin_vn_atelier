"""Single-purpose Playnite bridge. The public reverse proxy only needs one POST route."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from aiohttp import web
from astrbot.api import logger

from .library import Library, _snapshot

ROUTE = "/gal-atelier/sync"
MAX_GAMES = 10000


class StaleSnapshot(ValueError):
    pass


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _number(value, limit: int) -> int:
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError("invalid counter")
    return value


def _validate(payload: dict) -> tuple[int, list[dict]]:
    if not isinstance(payload, dict) or payload.get("protocol") != 1:
        raise ValueError("invalid protocol")
    seq = _number(payload.get("seq"), 2**63 - 1)
    games = payload.get("games")
    if not seq or not isinstance(games, list) or len(games) > MAX_GAMES:
        raise ValueError("invalid snapshot")
    ids = set()
    now = int(time.time())
    for g in games:
        if not isinstance(g, dict) or set(g) != {
            "id",
            "title",
            "vndb",
            "bgm",
            "seconds",
            "last",
            "plays",
            "completion",
        }:
            raise ValueError("invalid fields")
        for field, pattern in (
            ("id", "l[0-9a-f]{32}"),
            ("vndb", "(?:v[1-9][0-9]{0,9})?"),
            ("bgm", "(?:b[1-9][0-9]{0,9})?"),
        ):
            if not isinstance(g[field], str) or not re.fullmatch(pattern, g[field]):
                raise ValueError("invalid reference")
        if g["id"] in ids:
            raise ValueError("duplicate local game")
        ids.add(g["id"])
        if (
            not isinstance(g["title"], str)
            or not g["title"].strip()
            or len(g["title"]) > 240
            or any(ord(c) < 32 for c in g["title"])
        ):
            raise ValueError("invalid title")
        g["title"].encode("utf-8")
        _number(g["seconds"], 10**10)
        _number(g["plays"], 10**8)
        _number(g["last"], now + 86400)
        if g["completion"] not in ("", "wish", "playing", "done", "paused", "dropped", "owned"):
            raise ValueError("invalid completion")
    return seq, games


class PlayniteBridge:
    def __init__(self, library: Library, port: int, *, after_sync=None):
        self.after_sync = after_sync
        self.library = library
        self.owner = library.binding.owner
        self.db = library.db
        self.port = port
        self.runner: web.AppRunner | None = None

    async def initialize(self) -> None:
        if not self.port or not self.owner:
            return
        app = web.Application(client_max_size=8 * 1024 * 1024)
        app.router.add_post(ROUTE, self.handle)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=5, auto_decompress=False)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", self.port).start()
        except OSError:
            await runner.cleanup()
            logger.error("[Gal工房] Playnite 本机端口不可用，请检查配置。其余功能继续运行。")
            return
        self.runner = runner
        logger.info("[Gal工房] Playnite 已就绪，仅监听本机回环地址。")

    async def terminate(self):
        if self.runner:
            await self.runner.cleanup()
            self.runner = None

    async def issue(self, label: str) -> str:
        if not self.owner:
            raise ValueError("请先在插件配置中指定适配器、群和 QQ 账号")
        token = "gpa_" + secrets.token_urlsafe(32)
        await self.db.execute(
            "INSERT OR REPLACE INTO device(owner,digest,label,created) VALUES(?,?,?,?)",
            self.owner,
            _digest(token),
            label.strip()[:40] or "Playnite",
            int(time.time()),
        )
        return token

    async def revoke(self):
        await self.db.execute("DELETE FROM device WHERE owner=?", self.owner)

    async def status(self):
        rows = await self.db.query(
            "SELECT label,created,synced,seq,count FROM device WHERE owner=?", self.owner
        )
        return {
            "configured": bool(self.owner),
            "listening": bool(self.runner),
            "device": rows[0] if rows else None,
            "route": ROUTE,
        }

    async def handle(self, request: web.Request) -> web.Response:
        auth = request.headers.get("Authorization", "")
        if not re.fullmatch(r"Bearer gpa_[\w-]{43}", auth, re.ASCII):
            raise web.HTTPUnauthorized()
        digest = _digest(auth[7:])
        if not await self.db.query(
            "SELECT 1 FROM device WHERE owner=? AND digest=?", self.owner, digest
        ):
            raise web.HTTPUnauthorized()
        if request.content_type != "application/json" or "Content-Encoding" in request.headers:
            raise web.HTTPUnsupportedMediaType()
        try:
            payload = json.loads((await request.read()).decode("utf-8-sig"))
            result = await self.ingest(digest, payload)
        except PermissionError:
            raise web.HTTPUnauthorized() from None
        except StaleSnapshot:
            raise web.HTTPConflict(text="older snapshot") from None
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise web.HTTPBadRequest(text="invalid snapshot") from None
        if self.after_sync:
            self.after_sync()
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    async def ingest(self, digest: str, payload: dict) -> dict[str, Any]:
        owner = self.owner
        seq, games = _validate(payload)
        now = int(time.time())

        def save(db):
            # Recheck inside the transaction so revocation also invalidates queued writes.
            device = db.execute(
                "SELECT * FROM device WHERE owner=? AND digest=?", (owner, digest)
            ).fetchone()
            if not device or not owner:
                raise PermissionError
            if device["seq"] > seq:
                raise StaleSnapshot
            if device["seq"] < seq:
                existing = {
                    r["local"]: r for r in db.execute("SELECT * FROM games WHERE owner=?", (owner,))
                }
                for g in games:
                    local = g["id"]
                    old = existing.pop(local, None)
                    seconds = g["seconds"]
                    peak = old["peak"] if old else seconds
                    if old and seconds > peak:
                        # Attribute increases to the observed last activity, never to an
                        # arbitrary week on first import, replay or a metadata-only edit.
                        last = g["last"]
                        if last and last >= old["last"]:
                            day = (
                                datetime.fromtimestamp(min(now, last), timezone.utc)
                                .astimezone()
                                .date()
                                .isoformat()
                            )
                            db.execute(
                                """INSERT INTO playdays VALUES(?,?,?,?)
                                ON CONFLICT(owner,day,local) DO UPDATE SET seconds=seconds+excluded.seconds""",
                                (owner, local, day, seconds - peak),
                            )
                    fields = ("title", "vndb", "bgm", "seconds", "plays", "last", "completion")
                    changed = not old or not old["present"] or any(g[k] != old[k] for k in fields)
                    if changed:
                        db.execute(
                            """INSERT OR REPLACE INTO games
                            (owner,local,title,vndb,bgm,manual,seconds,peak,plays,last,completion,present,updated)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?)""",
                            (
                                owner,
                                local,
                                g["title"],
                                g["vndb"],
                                g["bgm"],
                                old["manual"] if old else None,
                                seconds,
                                max(seconds, peak),
                                g["plays"],
                                g["last"],
                                g["completion"],
                                now,
                            ),
                        )
                db.executemany(
                    "UPDATE games SET present=0 WHERE owner=? AND local=?",
                    [(owner, key) for key, row in existing.items() if row["present"]],
                )
                db.execute(
                    "UPDATE device SET synced=?,seq=?,count=? WHERE owner=?",
                    (now, seq, len(games), owner),
                )
            view = _snapshot(db, owner)
            # Only return explicitly managed shelf items, never a second user's data.
            shelf = [
                {
                    "ref": r["ref"],
                    "title": r["title"],
                    "status": r["status"],
                    "local": [g["id"] for g in r["local"]],
                }
                for r in view["entries"]
                if r["manual"] or r["favorite"]
            ]
            return {
                "protocol": 1,
                "count": device["count"] if device["seq"] == seq else len(games),
                "seconds": view["seconds"],
                "week": sum(view["week"]),
                "shelf": shelf,
                # Display-only directory overrides. The PC never writes these into game metadata.
                "links": {
                    g["id"]: g["manual"] if g["manual"] is not None else f"{r['vndb']} {r['bgm']}"
                    for r in view["entries"]
                    for g in r["local"]
                    if g["present"] and (g["manual"] is not None or g["catalog"])
                },
            }

        return await self.db.run(save, write=True)
