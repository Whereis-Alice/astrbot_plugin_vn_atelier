"""每日推送的全局内容过滤。"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence

from ..settings import PushFilterSettings
from ..types import Vn, VndbCharacterResponse, VndbVnResponse
from ..types.bangumi import BangumiSubject, infobox_values

_AI_KEYWORDS = (
    "AI",
    "A.I.",
    "AIGC",
    "人工智能",
    "人工知能",
    "生成式人工智能",
    "生成式AI",
    "生成AI",
    "AI生成",
    "AI绘图",
    "AI画图",
    "Stable Diffusion",
    "Midjourney",
    "ChatGPT",
    "大语言模型",
    "生成式内容",
)
_ASCII_WORD = re.compile(r"^[a-z0-9]+$", re.IGNORECASE)


def _normalise(value: object) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(value)).casefold().split())


def _compact(value: str) -> str:
    return re.sub(r"[\s_\-]+", "", value)


class PushContentFilter:
    """判断每日推送中的作品和角色是否命中排除项。"""

    def __init__(self, settings: PushFilterSettings) -> None:
        self.settings = settings
        source_terms = (
            (*_AI_KEYWORDS, *settings.exclude_keywords)
            if settings.exclude_ai
            else settings.exclude_keywords
        )
        if settings.exclude_generated:
            source_terms = (
                *source_terms,
                "AI-generated",
                "AI generated",
                "AIGC",
                "生成AI",
                "AI绘图",
                "AI作画",
                "AI生成",
                "生成式素材",
                "AIイラスト",
                "AI画像生成",
            )
        self._terms = tuple(
            dict.fromkeys(_normalise(term) for term in source_terms if _normalise(term))
        )

    @property
    def enabled(self) -> bool:
        return bool(self._terms)

    def _matches(self, parts: Sequence[object]) -> bool:
        if not self.enabled:
            return False
        source = _normalise(" ".join(str(part) for part in parts if str(part).strip()))
        compact = _compact(source)
        for term in self._terms:
            if _ASCII_WORD.fullmatch(term):
                token = re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", re.IGNORECASE)
                if token.search(source.replace(".", " ")):
                    return True
            elif _compact(term) in compact:
                return True
        return False

    @staticmethod
    def _vndb_work_parts(work: VndbVnResponse | Vn) -> list[object]:
        parts: list[object] = [work.id, work.title, work.alttitle, *(work.aliases or [])]
        if isinstance(work, VndbVnResponse):
            parts.extend([work.description or ""])
            parts.extend(
                item
                for developer in work.developers or []
                for item in (developer.name, developer.original or "")
            )
        return parts

    @staticmethod
    def _bangumi_parts(subject: BangumiSubject) -> list[object]:
        parts: list[object] = [subject.name, subject.name_cn, subject.summary, subject.platform]
        parts.extend(str(tag.get("name", "")) for tag in subject.tags)
        for item in subject.infobox:
            parts.append(item.get("key", ""))
            parts.extend(
                text
                for text in infobox_values(item.get("value"))
                if not text.lower().startswith(("http://", "https://"))
            )
        return parts

    def work_excluded(
        self, work: VndbVnResponse | Vn, subject: BangumiSubject | None = None
    ) -> bool:
        parts = self._vndb_work_parts(work)
        if subject is not None:
            parts.extend(self._bangumi_parts(subject))
        return self._matches(parts)

    def character_excluded(
        self,
        character: VndbCharacterResponse,
        works: Sequence[VndbVnResponse | Vn] = (),
        subjects: Mapping[str, BangumiSubject | None] | None = None,
    ) -> bool:
        parts: list[object] = [
            character.id,
            character.name,
            character.original or "",
            *(character.aliases or []),
        ]
        if self._matches(parts):
            return True
        subjects = subjects or {}
        return any(self.work_excluded(work, subjects.get(work.id)) for work in works)
