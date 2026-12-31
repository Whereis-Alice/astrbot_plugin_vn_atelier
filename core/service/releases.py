"""Check language, platform, edition, and machine translation on the *same* release."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime

from astrbot.api import logger

from ..types import Tips
from .library import Library, ref_id

PLATFORMS = {
    "win": "Windows",
    "lin": "Linux",
    "mac": "macOS",
    "swi": "Switch",
    "psv": "PS Vita",
    "ps4": "PS4",
    "ps5": "PS5",
    "and": "Android",
    "ios": "iOS",
    "web": "Web",
}
LANGUAGES = {"zh-Hans": "简中", "zh-Hant": "繁中", "zh": "中文"}
ALIASES = {
    "windows": "win",
    "pc": "win",
    "linux": "lin",
    "macos": "mac",
    "switch": "swi",
    "ns": "swi",
    "psvita": "psv",
    "安卓": "and",
    "android": "and",
    "网页": "web",
    "电脑": "win",
}
FIELDS = "id,languages{lang,mtl},vns{id,rtype},platforms,released,official,patch,minage,has_ero"


def combine(op, items):
    return items[0] if len(items) == 1 else [op, *items]


def published(stamp: str) -> bool:
    try:
        return len(stamp) == 10 and date.fromisoformat(stamp) <= datetime.now().date()
    except (ValueError, TypeError):
        return False


def stamp_label(stamp: str) -> str:
    if not stamp or stamp == "tba":
        return "日期待定"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp):
        return f"{stamp} · 日期未完整"
    return f"{stamp} · {'已发行' if published(stamp) else '计划发行'}"


@dataclass
class Rule:
    language: str = ""
    platform: str = ""
    official: bool = False
    patch: bool = False
    non_mtl: bool = False

    def consume(self, value: str) -> bool:
        part = value.lower()
        platform = ALIASES.get(part, part)
        if platform in PLATFORMS:
            self.platform = platform
        elif part in {
            "中文",
            "简中",
            "繁中",
            "官中",
            "官方中文",
            "官方简中",
            "官方繁中",
            "汉化",
            "汉化补丁",
            "简体中文",
            "繁体中文",
        }:
            self.official |= part.startswith("官")
            self.patch |= part.endswith("补丁")
            new_lang = "zh-Hans" if "简" in part else "zh-Hant" if "繁" in part else "zh"
            if new_lang != "zh" or not self.language:
                self.language = new_lang
        elif part in {"补丁", "patch"}:
            self.patch = True
        elif part in {"非机翻", "-机翻", "人工翻译"}:
            self.non_mtl = True
        else:
            return False
        return True

    @classmethod
    def parse(cls, value: str):
        r = cls()
        for token in re.sub("ps +vita", "psvita", value, flags=re.I).split():
            if not r.consume(token):
                raise Tips(
                    "版本条件支持 官中、简中、繁中、补丁、非机翻、Windows 和 Switch 等平台。"
                )
        return r

    @property
    def label(self):
        return " ".join(
            x
            for x in (
                "官中" if self.official else "",
                LANGUAGES.get(self.language, "中文")
                if not self.official or self.language in ("zh-Hans", "zh-Hant")
                else "",
                PLATFORMS.get(self.platform, ""),
                "补丁" if self.patch else "",
                "非机翻" if self.non_mtl else "",
            )
            if x
        )

    def accepts(self, row: dict, *, available: bool = False, safe: bool = False) -> bool:
        if self.platform and self.platform not in row["platforms"]:
            return False
        if self.language and self.language != "zh" and self.language != row["lang"]:
            return False
        if self.official and row["official"] is not True:
            return False
        if self.patch and row["patch"] is not True:
            return False
        if self.non_mtl and row["mtl"] is not False:
            return False
        if safe and (row["ero"] is not False or (row["minage"] or 0) >= 18):
            return False
        return not available or (published(row["released"]) and row["kind"] == "complete")


def describe(row: dict) -> str:
    platforms = " / ".join(PLATFORMS.get(p, p) for p in row["platforms"]) or "平台未知"
    source = {True: "官方", False: "非官方", None: "来源待核"}.get(row["official"], "")
    kind = {"complete": "完整", "partial": "部分", "trial": "试玩"}.get(row["kind"], "范围待核")
    patch = {True: "补丁", False: "发行版", None: "形式待核"}.get(row["patch"], "形式待核")
    auto = {True: " · 机翻", False: "", None: " · 机翻未知"}.get(row["mtl"], "")
    return f"{platforms} · {source}{LANGUAGES[row['lang']]}{patch} · {kind}{auto}"


def expand(item: dict, vid: str) -> list[dict]:
    relation = next((v for v in item.get("vns", []) if v.get("id") == vid), None)
    if not relation or not re.fullmatch(r"r\d+", item.get("id", "")):
        return []
    return [
        {
            "id": item["id"],
            "lang": lang["lang"],
            "mtl": lang.get("mtl"),
            "kind": relation.get("rtype"),
            "platforms": item.get("platforms") or [],
            "released": item.get("released") or "",
            "official": item.get("official"),
            "patch": item.get("patch"),
            "ero": item.get("has_ero"),
            "minage": item.get("minage"),
        }
        for lang in item.get("languages", [])
        if lang.get("lang") in LANGUAGES
    ]


def fingerprint(rows: list[dict]) -> dict:
    return {r["id"] + "." + r["lang"]: r["released"] for r in rows}


class Releases:
    def __init__(self, vndb, library: Library, safe: bool):
        self.vndb = vndb
        self.library = library
        self.db = library.db
        self.safe = safe
        self.cache = {}
        self.lock = asyncio.Lock()

    async def get(self, ids: list[str]) -> dict[str, list[dict]]:
        ids = list(dict.fromkeys(ids))
        if not all(re.fullmatch(r"v[1-9]\d{0,9}", v) for v in ids):
            raise Tips("请先关联 VNDB 作品。")
        async with self.lock:
            now = time.monotonic()
            missing = [
                vid for vid in ids if vid not in self.cache or self.cache[vid][0] + 1800 < now
            ]
            for start in range(0, len(missing), 10):
                chunk = missing[start : start + 10]
                raw = []
                for page in range(1, 6):
                    data = await self.vndb.releases(chunk, page, FIELDS)
                    raw.extend(data["results"])
                    if not data.get("more"):
                        break
                else:
                    raise Tips("版本资料过多，请缩小范围后重试。")
                for vid in chunk:
                    rows = [r for item in raw for r in expand(item, vid)]
                    self.cache[vid] = (now, rows)
            result = {vid: self.cache[vid][1] for vid in ids}
            while len(self.cache) > 512:
                self.cache.pop(next(iter(self.cache)))
            return result

    async def select(self, vid, rule):
        rows = (await self.get([vid]))[vid]
        return [r for r in rows if rule.accepts(r, safe=self.safe)]

    async def follow(self, owner, target, ref, title, rule: Rule):
        if not self.library.binding.allowed(owner, target) or not ref_id(ref).startswith("v"):
            raise Tips("无法为这个会话设置版本提醒。")
        if not await self.db.query(
            "SELECT 1 FROM watches WHERE owner=? AND target=? AND ref=? AND rule=?",
            owner,
            target,
            ref,
            rule.label,
        ):
            current = fingerprint(await self.select(ref, rule))
            if not await self.db.execute(
                """INSERT OR IGNORE INTO watches(owner,target,ref,title,rule,baseline,checked)
                    SELECT ?,?,?,?,?,?,? WHERE (SELECT count(*) FROM watches WHERE owner=?)<50""",
                owner,
                target,
                ref,
                title,
                rule.label,
                json.dumps(current, sort_keys=True),
                int(time.time()),
                owner,
            ):
                raise Tips("已关注，或已达到每人 50 条的上限。")
        else:
            await self.db.execute(
                "UPDATE watches SET muted=0 WHERE owner=? AND target=? AND ref=? AND rule=?",
                owner,
                target,
                ref,
                rule.label,
            )

    async def change(self, owner, target, ref, action, rule=""):
        sql = {
            "取消关注": "DELETE FROM watches",
            "静默": "UPDATE watches SET muted=1",
            "恢复提醒": "UPDATE watches SET muted=0",
        }[action]
        return await self.db.execute(
            sql + " WHERE owner=? AND target=? AND ref=? AND (?='' OR rule=?)",
            owner,
            target,
            ref,
            rule,
            rule,
        )

    async def check(self, notify):
        """Batch by work. Atomically claim the change before handing it to the adapter."""
        watches = await self.db.query("SELECT * FROM watches ORDER BY checked")
        watches = [w for w in watches if self.library.binding.allowed(w["owner"], w["target"])]
        for i in range(0, len(watches), 30):
            batch = watches[i : i + 30]
            try:
                found = await asyncio.wait_for(self.get([w["ref"] for w in batch]), timeout=55)
            except Exception as error:
                logger.warning("[Gal工房] 暂缓版本检查（%s）", type(error).__name__)
                continue
            for w in batch:
                rule = Rule.parse(w["rule"])
                rows = [r for r in found[w["ref"]] if rule.accepts(r, safe=self.safe)]
                previous = json.loads(w["baseline"])
                latest = fingerprint(rows)
                changed = [
                    r for r in rows if previous.get(r["id"] + "." + r["lang"]) != r["released"]
                ]
                updated = json.dumps({**previous, **latest}, sort_keys=True)
                claimed = await self.db.execute(
                    """UPDATE watches SET baseline=?,checked=? WHERE owner=? AND target=?
                  AND ref=? AND rule=? AND baseline=? AND muted=?""",
                    updated,
                    int(time.time()),
                    w["owner"],
                    w["target"],
                    w["ref"],
                    w["rule"],
                    w["baseline"],
                    w["muted"],
                )
                if not claimed or not changed or w["muted"]:
                    continue
                try:
                    await notify(w, changed)
                except Exception as error:
                    logger.warning("[Gal工房] 版本提醒未确认（%s）", type(error).__name__)
                    await self.db.count("watch_failed")
