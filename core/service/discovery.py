"""Explainable VNDB shortlists. Never relax strict filters to fill a card."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime

from ..types import Tips, VndbVnResponse
from .releases import LANGUAGES, PLATFORMS, Releases, Rule, combine, describe

TAGS = {
    "校园": "g48",
    "高中": "g48",
    "恐怖": "g7",
    "日常": "g454",
    "恋爱": "g96",
    "剧情": "g147",
    "科幻": "g105",
    "悬疑": "g19",
    "喜剧": "g104",
    "奇幻": "g2",
    "泣系": "g596",
    "催泪": "g596",
    "百合": "g97",
    "时间旅行": "g249",
    "失忆": "g152",
    "多结局": "g148",
    "无选项": "g709",
    "青梅竹马": "g201",
    "惊悚": "g789",
    "血腥": "g161",
    "AI素材": "g3663",
    "AI题材": "g755",
    "全年龄": "g235",
}
NAMES = {v: k for k, v in reversed(TAGS.items())}
HOURS = re.compile(r"^(\d{1,3}(?:\.\d)?)\s*(?:小时|h|时)(?:以内|内|以下)?$", re.I)


def is_title(raw: str) -> bool:
    """Treat an unqualified phrase as one title. Never drop a mixed-in constraint."""
    words = raw.replace("，", " ").replace(",", " ").split()
    if not words:
        return False
    return not any(
        t in TAGS
        or t in {"短作", "短篇"}
        or t.startswith(("-", "－"))
        or HOURS.fullmatch(t)
        or Rule().consume(t)
        or re.fullmatch(r"g[1-9][0-9]{0,7}", t)
        for t in words
    )


@dataclass
class Request:
    rule: Rule = field(default_factory=Rule)
    positive: dict[str, str] = field(default_factory=dict)
    negative: dict[str, str] = field(default_factory=dict)
    minutes: int = 0
    similar: bool = False

    @property
    def chinese(self):
        return self.rule.language or self.rule.official or self.rule.patch or self.rule.non_mtl

    @property
    def label(self):
        parts = [
            self.rule.label if self.chinese else PLATFORMS.get(self.rule.platform, ""),
            *self.positive.values(),
            *("排除" + x for x in self.negative.values()),
            f"均值 ≤ {self.minutes / 60:g} 小时" if self.minutes else "",
        ]
        return " · ".join(x for x in parts if x) or "不限题材"

    def filters(self, safe: bool):
        filters = [["votecount", ">=", 5], ["released", "<=", datetime.now().date().isoformat()]]
        if self.positive:
            filters.append(
                combine(
                    "or" if self.similar else "and",
                    [["tag", "=", [k, 0, 1.0]] for k in self.positive],
                )
            )
        filters.extend(["tag", "!=", [k, 2, 0.5]] for k in self.negative)
        if self.minutes and self.minutes <= 600:
            filters.append(["or", ["length", "=", 1], ["length", "=", 2]])
        release = []
        if self.chinese:
            if self.rule.language in {"zh-Hans", "zh-Hant"}:
                release.append(["lang", "=", self.rule.language])
            else:
                release.append(["or", *(["lang", "=", code] for code in LANGUAGES)])
        if self.rule.platform:
            release.append(["platform", "=", self.rule.platform])
        if self.rule.official:
            release.append(["official", "=", 1])
        if self.rule.patch:
            release.append(["patch", "=", 1])
        if safe:
            release.append(["has_ero", "!=", 1])
        if release:
            filters.append(["release", "=", combine("and", release)])
        return ["and", *filters]

    def eligible(self, vn, excluded: set[str]):
        if vn.id in excluded:
            return False
        if self.minutes and (not vn.length_minutes or vn.length_minutes > self.minutes):
            return False
        if any(t["id"] in self.negative and (t.get("rating") or 0) >= 0.5 for t in vn.tags):
            return False
        tags = visible_tags(vn)
        return not self.positive or (
            bool(tags.keys() & self.positive.keys())
            if self.similar
            else self.positive.keys() <= tags.keys()
        )


def visible_tags(vn):
    return {
        t["id"]: t.get("rating") or 0
        for t in vn.tags
        if t.get("spoiler") == 0 and (t.get("rating") or 0) >= 1.0
    }


def score(vn, query):
    tags = visible_tags(vn)
    return (
        (vn.rating or 0)
        + min(6, math.log1p(vn.votecount or 0))
        + sum(tags.get(t, 0) * 3 for t in query.positive)
        + min(4, math.log1p(vn.length_votes or 0))
    )


@dataclass
class Candidate:
    vn: VndbVnResponse
    reasons: list[str]


class Discovery:
    def __init__(self, vndb, releases: Releases):
        self.vndb = vndb
        self.releases = releases

    async def parse(self, raw: str) -> Request:
        result = Request()
        tokens = raw.replace("，", " ").replace(",", " ").split()
        if len(tokens) > 10 or len(raw) > 180:
            raise Tips("请将筛选条件控制在 10 个以内。")
        for token in tokens:
            if result.rule.consume(token):
                continue
            if token in ("短篇", "短作"):
                result.minutes = 360
                continue
            match = HOURS.fullmatch(token)
            if match and float(match[1]) > 0:
                result.minutes = round(float(match[1]) * 60)
                continue
            negative = token.startswith(("-", "－"))
            word = token.lstrip("-－")
            if not word:
                raise Tips("请在减号后面填写要排除的标签。")
            if word in TAGS:
                key, label = TAGS[word], word
            elif re.fullmatch("g[1-9][0-9]{0,7}", word):
                key, label = word, NAMES.get(word, word)
            else:
                key, label = await self.vndb.resolve_tag(word.replace("_", " "))
                if not key or label.lower() != word.replace("_", " ").lower():
                    raise Tips(
                        f"未能准确识别「{word}」，可用 校园、恋爱、日常、悬疑、科幻、泣系 或 VNDB 标签 ID。"
                    )
            (result.negative if negative else result.positive)[key] = label
        if result.positive.keys() & result.negative.keys():
            raise Tips("同一标签不能同时要求和排除。")
        if result.chinese and not result.rule.platform:
            result.rule.platform = "win"
        return result

    async def similar(self, vid: str, raw: str = "") -> Request:
        found = await self.vndb.discovery(["id", "=", vid])
        if not found:
            raise Tips("这部作品还没有可参考的标签。")
        tags = visible_tags(found[0])
        query = await self.parse(raw)
        for key in sorted(tags, key=tags.get, reverse=True):
            if key in NAMES and key not in {"g23", "g235", "g3663"} and key not in query.negative:
                query.positive[key] = NAMES[key]
                if len(query.positive) >= 3:
                    break
        if not query.positive:
            raise Tips("缺少可信的无剧透标签，请改用「工房 找」并指定类型。")
        query.similar = True
        return query

    async def select(
        self, query: Request, excluded: set[str], page: int = 1
    ) -> tuple[list[Candidate], int]:
        raw = await self.vndb.discovery(query.filters(self.releases.safe), page=page)
        unknown = sum(1 for v in raw if not v.length_minutes and v.id not in excluded)
        pool = sorted(
            (v for v in raw if query.eligible(v, excluded)),
            key=lambda v: score(v, query),
            reverse=True,
        )
        chosen = []
        avoid = set()
        for start in range(0, min(30, len(pool)), 10):
            batch = pool[start : start + 10]
            versions = await self.releases.get([v.id for v in batch]) if query.chinese else {}
            for vn in batch:
                if vn.id in avoid or any(
                    t.get("id") in {c.vn.id for c in chosen} for t in vn.relations
                ):
                    continue
                notes = []
                if query.chinese:
                    options = [
                        row
                        for row in versions[vn.id]
                        if query.rule.accepts(row, available=True, safe=self.releases.safe)
                    ]
                    if not options:
                        continue
                    best = max(
                        options,
                        key=lambda r: (
                            r["mtl"] is False,
                            r["official"] is True,
                            not r["patch"],
                            r["released"],
                        ),
                    )
                    notes.append(describe(best))
                elif query.rule.platform:
                    notes.append(PLATFORMS[query.rule.platform] + " 有发行记录 · 语言待核")
                tags = visible_tags(vn)
                words = [label for key, label in query.positive.items() if key in tags] or [
                    NAMES[t] for t in sorted(tags, key=tags.get, reverse=True) if t in NAMES
                ][:3]
                notes.append(
                    ("、".join(words) or "社区高分")
                    + "  ·  "
                    + f"VNDB {vn.rating or 0:g} / 100（{vn.votecount or 0} 票）"
                )
                if vn.length_minutes:
                    notes.append(
                        f"均值 {vn.length_minutes / 60:.1f} 小时 · {vn.length_votes or 0} 份时长样本"
                        + ("，样本较少" if (vn.length_votes or 0) < 10 else "，个人路线有差异")
                    )
                else:
                    notes.append("时长未确认 · 缺少玩家记录")
                chosen.append(Candidate(vn, notes))
                avoid.update(t["id"] for t in vn.relations if t.get("id"))
                if len(chosen) == 3:
                    return chosen, unknown
        return chosen, unknown
