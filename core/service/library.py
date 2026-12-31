"""Personal shelf, explicit catalogue links and absolute Playnite counters."""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from ..types import Tips
from .storage import Storage

STATES = {
    "wish": "想玩",
    "playing": "在玩",
    "done": "玩过",
    "paused": "搁置",
    "dropped": "弃坑",
    "owned": "已入库",
    "recorded": "有游玩记录",
    "saved": "已收藏",
}
REF = re.compile(r"(?:[vb][1-9]\d{0,9}|l[0-9a-f]{32})", re.ASCII)


def ref_id(value: str) -> str:
    value = re.sub(r"^(?:bgm|bangumi)[:# ]?", "b", value.strip().lower())
    if not REF.fullmatch(value):
        raise ValueError("请使用 VNDB ID 或 Bangumi ID，如 v4、b13")
    return value


def owner_of(event: Any) -> str:
    return f"{event.get_platform_name()}:{event.get_sender_id()}"


@dataclass(frozen=True)
class Binding:
    platform: str = ""
    group: str = ""
    account: str = ""

    @property
    def owner(self) -> str:
        if not (self.platform and self.group.isdecimal() and self.account.isdecimal()):
            return ""
        return f"aiocqhttp:{self.account}@{self.platform}:GroupMessage:{self.group}"

    @property
    def target(self) -> str:
        return f"{self.platform}:GroupMessage:{self.group}" if self.owner else ""

    def allowed(self, owner: str, target: str) -> bool:
        if "@" in owner:
            return owner == self.owner and target == self.target
        return bool(owner) and (
            not self.owner or owner != self.owner.split("@")[0] or target == self.target
        )

    def check(self, event: Any) -> str:
        owner = owner_of(event)
        if not event.get_sender_id() or not self.allowed(owner, str(event.unified_msg_origin)):
            raise Tips("请在为此账号设置的群内管理个人游戏库。")
        return self.owner if self.owner and owner == self.owner.split("@")[0] else owner


def duration(seconds: int) -> str:
    minutes = seconds // 60
    if minutes >= 60:
        return f"{minutes // 60} 小时 {minutes % 60} 分"
    return f"{minutes} 分钟" if minutes or not seconds else "不足 1 分钟"


def _local_links(game: dict) -> tuple[str, str]:
    manual = game["manual"]
    if manual is not None:
        return (manual if manual.startswith("v") else "", manual if manual.startswith("b") else "")
    return game["vndb"], game["bgm"]


def _snapshot(db: sqlite3.Connection, owner: str) -> dict:
    """Collapse only explicit, unambiguous links. Names never identify a game."""
    rows = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM games WHERE owner=? ORDER BY present DESC,last DESC", (owner,)
        )
    ]
    today = datetime.now().date()
    monday = today - timedelta(days=today.weekday())
    week = [0] * 7
    times: dict[str, int] = {}
    for item in db.execute(
        "SELECT local,day,seconds FROM playdays WHERE owner=? AND day BETWEEN ? AND ?",
        (owner, monday.isoformat(), today.isoformat()),
    ):
        times[item["local"]] = times.get(item["local"], 0) + item["seconds"]
        week[date.fromisoformat(item["day"]).weekday()] += item["seconds"]

    # Never rewrite a Playnite ID or a manual override. Ignore cross-site joins
    # when either side identifies several local works or the PC disagrees.
    catalog = dict(
        db.execute("SELECT bgm,vndb FROM catalog_links WHERE owner=? AND vndb!=''", (owner,))
    )
    occupied = {v for g in rows if (v := _local_links(g)[0])}
    reverse: dict[str, set[str]] = {}
    for game in rows:
        bid = game["bgm"]
        if game["manual"] is None and bid in catalog:
            reverse.setdefault(catalog[bid], set()).add(bid)
    for game in rows:
        vid = catalog.get(game["bgm"])
        if (
            game["manual"] is None
            and not game["vndb"]
            and vid
            and vid not in occupied
            and len(reverse[vid]) == 1
        ):
            game["catalog"] = True
            game["vndb"] = vid
    evidence: dict[str, set[str]] = {}
    for game in rows:
        vid, bid = _local_links(game)
        if vid and bid:
            evidence.setdefault(bid, set()).add(vid)
    aliases = {k: next(iter(v)) for k, v in evidence.items() if len(v) == 1}
    index: dict[str, dict] = {}

    def ensure(ref, title):
        ref = aliases.get(ref, ref)
        return index.setdefault(
            ref,
            {
                "ref": ref,
                "title": title or ref,
                "vndb": ref if ref.startswith("v") else "",
                "bgm": ref if ref.startswith("b") else "",
                "seconds": 0,
                "plays": 0,
                "last": 0,
                "week": 0,
                "updated": 0,
                "status": "saved",
                "manual": False,
                "favorite": False,
                "present": False,
                "local": [],
                "completion": "",
            },
        )

    for game in rows:
        vid, bid = _local_links(game)
        ref = vid or bid or game["local"]
        aliases[game["local"]] = aliases.get(ref, ref)
        entry = ensure(ref, game["title"])
        entry["local"].append(
            {
                "id": game["local"],
                "title": game["title"],
                "manual": game["manual"],
                "catalog": game.get("catalog", False),
                "present": bool(game["present"]),
            }
        )
        if bid and len(evidence.get(bid, ())) <= 1:
            entry["bgm"] = bid
        entry["week"] += times.get(game["local"], 0)
        entry["seconds"] += game["seconds"]
        entry["plays"] += game["plays"]
        if not entry["completion"] or game["last"] > entry["last"]:
            entry["completion"] = game["completion"]
        entry["last"] = max(entry["last"], game["last"])
        entry["updated"] = max(entry["updated"], game["updated"])
        entry["present"] |= bool(game["present"])
        entry["status"] = entry["completion"] or (
            "recorded" if entry["seconds"] or entry["plays"] else "owned"
        )
    for item in db.execute("SELECT * FROM favorite WHERE owner=? AND kind='vn'", (owner,)):
        entry = ensure(item["ref"], item["title"])
        entry["favorite"] = True
        entry["updated"] = max(entry["updated"], int(item["added"]))
    for item in db.execute("SELECT * FROM shelf WHERE owner=? ORDER BY updated", (owner,)):
        entry = ensure(item["ref"], item["title"])
        entry.update(
            status=item["status"], manual=True, updated=max(entry["updated"], item["updated"])
        )
    entries = sorted(
        index.values(), key=lambda r: (r["updated"], r["last"], r["title"]), reverse=True
    )
    return {
        "entries": entries,
        "seconds": sum(x["seconds"] for x in entries),
        "week": week,
        "monday": monday.isoformat(),
        "plays": sum(x["plays"] for x in entries),
        "active": sum(x["present"] for x in entries),
        "last": max((x["last"] for x in entries), default=0),
        "aliases": aliases,
    }


class Library:
    def __init__(self, db: Storage, binding: Binding):
        self.db = db
        self.binding = binding

    async def read(self, owner: str) -> dict:
        return await self.db.run(lambda db: _snapshot(db, owner))

    async def set_status(self, owner: str, ref: str, title: str, status: str) -> None:
        ref = ref_id(ref)
        if status not in {*STATES, "auto"} or status == "recorded" or not owner:
            raise ValueError("未知状态或用户")

        def update(db):
            view = _snapshot(db, owner)
            key = view["aliases"].get(ref, ref)
            record = next((r for r in view["entries"] if r["ref"] == key), None)
            if not record and key.startswith("l"):
                raise ValueError("找不到这条 Playnite 记录")
            # An alias may have acquired its first explicit link since it was saved.
            keys = [key, *(k for k, v in view["aliases"].items() if v == key)]
            db.executemany("DELETE FROM shelf WHERE owner=? AND ref=?", [(owner, k) for k in keys])
            if status == "auto":
                return
            if not record and len(view["entries"]) >= 15000:
                raise ValueError("游戏库已满")
            label = (title or (record or {}).get("title") or key)[:240]
            db.execute(
                "INSERT INTO shelf VALUES (?,?,?,?,?)",
                (owner, key, label, status, int(time.time())),
            )

        await self.db.run(update, write=True)

    async def link(self, owner: str, local: str, target: str | None) -> None:
        if not ref_id(local).startswith("l") or not owner:
            raise ValueError("无效的本地标识")
        if target and not ref_id(target).startswith(("b", "v")):
            raise ValueError("请输入 v 或 b 开头的作品编号")
        if not await self.db.execute(
            "UPDATE games SET manual=?,updated=? WHERE owner=? AND local=?",
            ref_id(target) if target else target,
            int(time.time()),
            owner,
            local,
        ):
            raise ValueError("此游戏不在库中")

    async def exclude(self, owner: str) -> set[str]:
        entries = (await self.read(owner))["entries"]
        return {
            r["vndb"]
            for r in entries
            if r["vndb"]
            and (r["seconds"] or r["status"] in {"playing", "done", "dropped", "paused"})
        }
