"""Short-lived, image-scoped references. No chat history or model prompts are stored."""

from __future__ import annotations

import copy
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from astrbot.api import message_components as comp

from ..types import Tips
from .library import REF, ref_id

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_INDEX = re.compile(r"(?:(?P<code>[A-Z][A-Z2-9]{3})[-. ]?)?(?P<n>\d{1,3})", re.ASCII)
DIRECT = re.compile(r"(?:[vb][1-9]\d{0,9}|bgm[:# ]?[1-9]\d{0,9})", re.I | re.ASCII)


@dataclass(frozen=True)
class Pick:
    ref: str
    title: str


@dataclass(frozen=True)
class Sheet:
    code: str
    picks: tuple[Pick, ...]
    query: str = ""
    private: bool = False


@dataclass
class Delivery:
    target: str
    user: str
    message: str
    sheet: Sheet
    at: float
    used: bool = False


def quote_id(event) -> str:
    return next((str(c.id) for c in event.get_messages() if isinstance(c, comp.Reply)), "")


class Choices:
    def __init__(self):
        self.records: deque[Delivery] = deque(maxlen=1024)

    def _prune(self):
        now = time.monotonic()
        while self.records and now - self.records[0].at > 86400:
            self.records.popleft()

    def prepare(self, data: dict[str, Any]) -> tuple[dict, Sheet | None]:
        self._prune()
        data = copy.deepcopy(data)
        picks = []

        def collect(item):
            ref = item.get("ref", "")
            if REF.fullmatch(ref):
                pick = Pick(
                    ref, item.get("work_title") or item.get("subtitle") or item.get("value") or ref
                )
                picks.append(pick)
                item["number"] = f"{len(picks):02d}"
                if "label" in item:
                    item["label"] = f"{len(picks):02d}  {item['label']}"
            for name in ("sections", "cards", "groups", "rows"):
                for child in item.get(name, []):
                    collect(child)

        collect(data)
        if not picks:
            return data, None
        seen = {r.sheet.code for r in self.records}
        while True:
            code = secrets.choice(_ALPHABET[:-8]) + "".join(
                secrets.choice(_ALPHABET) for _ in range(3)
            )
            if code not in seen:
                break
        data["ticket"] = code
        data["action_line"] = data.get("action_line") or "引用此图回复「想玩 1」或「版本 1」"
        return data, Sheet(code, tuple(picks), data.get("query", ""), bool(data.get("private")))

    def register(self, target: str, user: str, sheet: Sheet | None, message=""):
        if sheet:
            self._prune()
            self.records.append(Delivery(target, user, str(message or ""), sheet, time.monotonic()))

    def lookup(self, event, *, code: str = "", require_quote: bool = False) -> Delivery | None:
        target = str(event.unified_msg_origin)
        user = str(event.get_sender_id())
        reply = quote_id(event)
        if require_quote and not reply:
            return None
        now = time.monotonic()
        eligible = [
            r
            for r in reversed(self.records)
            if r.target == target
            and (not r.user or r.user == user)
            and now - r.at < (1200 if r.user else 86400)
        ]
        if reply:
            return next(
                (r for r in eligible if r.message == reply and (not code or r.sheet.code == code)),
                None,
            )
        if code:
            found = [r for r in eligible if r.sheet.code == code]
            return found[0] if len(found) == 1 else None
        own = next((r for r in eligible if r.user), None)
        if own:
            return own
        public = [r for r in eligible if not r.user and now - r.at < 600]
        return public[0] if len(public) == 1 else None

    def resolve(self, event, value: str) -> tuple[Pick, Delivery | None]:
        value = value.strip()
        if DIRECT.fullmatch(value):
            ref = ref_id(value)
            return Pick(ref, ref), None
        match = _INDEX.fullmatch(value.upper() or "1")
        if not match:
            raise Tips("请填写作品编号，如「工房 想玩 2」「工房 想玩 ABCD-2」或「工房 想玩 v4」。")
        found = self.lookup(event, code=match["code"] or "")
        if not found:
            raise Tips(
                "找不到唯一对应的卡片。请引用原图，或使用图上的短码和序号。个人卡片保留 20 分钟。"
            )
        if not value and len(found.sheet.picks) > 1:
            raise Tips("请加上图片里的作品序号，如「想玩 2」。")
        index = int(match["n"])
        if not 1 <= index <= len(found.sheet.picks):
            raise Tips(f"这张图的作品序号为 1 至 {len(found.sheet.picks)}。")
        return found.sheet.picks[index - 1], found
