"""LLM 函数工具。

把工房的公开检索能力暴露给大模型，用户不必记住指令格式，直接说
「帮我查一下 Clannad 的评分」也能拿到 Bangumi 优先的数据。返回值刻意是纯文本
而不是图片：函数调用的结果要进模型上下文，文本才有意义。

默认关闭（配置项 limitSetting.enableLlmTools），因为工具会占用模型的上下文
预算，并不是所有部署都需要。
"""

from __future__ import annotations

from typing import Any, ClassVar

from astrbot.api import FunctionTool, logger
from astrbot.core.agent.run_context import ContextWrapper
from astrbot.core.agent.tool import ToolExecResult
from pydantic.dataclasses import dataclass

from ..service.bangumi import subject_id
from ..service.choices import DIRECT
from ..service.releases import Rule, describe, stamp_label
from ..types import CommandType, Tips
from ..utils import character_lines, clip, producer_lines, vn_lines
from ..utils.bangumi import bangumi_lines, match_lines

_LOG = "[Gal工房]"

_MAX_ITEMS = 3
"""单次工具调用最多返回的条目数，避免刷爆模型上下文。"""

_MAX_CHARS = 1200
"""返回文本的字符上限。"""

_KEYWORD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "keyword": {
            "type": "string",
            "description": "检索词或按工具说明填写的作品编号和筛选条件。",
        }
    },
    "required": ["keyword"],
}


def _block(headline: str, lines: list[str]) -> str:
    return "\n".join([headline, *[f"  {line}" for line in lines]])


def _wrap(command: CommandType, blocks: list[str]) -> str:
    if not blocks:
        return "没有找到匹配的条目。"
    text = "\n\n".join(blocks)
    logger.debug("%s LLM 工具 %s 返回 %s 个条目", _LOG, command.value, len(blocks))
    return clip(text, _MAX_CHARS)


@dataclass
class _AtelierTool(FunctionTool):
    """工房工具基类。

    runtime 声明成 ClassVar，这样它不会变成 pydantic 字段（否则每次注册
    都要对整个依赖容器做一遍校验）；实例化后再逐个赋值即可。
    """

    runtime: ClassVar[Any] = None

    def _keyword(self, kwargs: dict[str, Any]) -> str:
        return str(kwargs.get("keyword") or "").strip()


@dataclass
class SearchVnTool(_AtelierTool):
    """按关键词查作品。"""

    async def call(self, context: ContextWrapper, **kwargs: Any) -> ToolExecResult:
        keyword = self._keyword(kwargs)
        if not keyword:
            return "缺少参数 keyword。"
        try:
            if self.runtime.settings.bangumi.enabled:
                try:
                    subjects = await self.runtime.bangumi.search(keyword, limit=_MAX_ITEMS)
                except Tips:
                    subjects = []
                if subjects:
                    return _wrap(
                        CommandType.BANGUMI,
                        [
                            _block(
                                f"《{item.display_title}》 · {item.vndb_id or f'b{item.id}'}",
                                bangumi_lines(item, compact=True),
                            )
                            for item in subjects
                        ],
                    )
            results = await self.runtime.vndb.request_by_vn(keyword)
        except Tips as error:
            return f"查询失败：{error.message}"
        blocks = []
        for item in results[:_MAX_ITEMS]:
            match = await self.runtime.bangumi.match_vn(item)
            blocks.append(
                _block(
                    f"《{item.display_title}》 · {item.id}", [*match_lines(match), *vn_lines(item)]
                )
            )
        return _wrap(CommandType.VN, blocks)


@dataclass
class SearchBangumiTool(_AtelierTool):
    async def call(self, context: ContextWrapper, **kwargs: Any) -> ToolExecResult:
        keyword = self._keyword(kwargs)
        if not keyword:
            return "缺少参数 keyword。"
        try:
            identifier = subject_id(keyword)
            if identifier:
                item = await self.runtime.bangumi.subject(identifier)
                items = [item] if item else []
            else:
                items = await self.runtime.bangumi.search(keyword, limit=_MAX_ITEMS)
            return _wrap(
                CommandType.BANGUMI,
                [
                    _block(f"《{item.display_title}》", bangumi_lines(item))
                    for item in items[:_MAX_ITEMS]
                ],
            )
        except Tips as error:
            return f"查询失败：{error.message}"


@dataclass
class SearchCharacterTool(_AtelierTool):
    """按关键词查角色。"""

    async def call(self, context: ContextWrapper, **kwargs: Any) -> ToolExecResult:
        keyword = self._keyword(kwargs)
        if not keyword:
            return "缺少参数 keyword。"
        try:
            results = await self.runtime.vndb.request_by_character(keyword)
        except Tips as error:
            return f"查询失败：{error.message}"
        options = self.runtime.settings.character.options
        blocks = [
            _block(item.display_name, character_lines(item, options=options))
            for item in results[:_MAX_ITEMS]
        ]
        return _wrap(CommandType.CHARACTER, blocks)


@dataclass
class SearchProducerTool(_AtelierTool):
    """按关键词查厂商及其代表作。"""

    async def call(self, context: ContextWrapper, **kwargs: Any) -> ToolExecResult:
        keyword = self._keyword(kwargs)
        if not keyword:
            return "缺少参数 keyword。"
        try:
            producers, groups = await self.runtime.vndb.request_by_producer(keyword)
        except Tips as error:
            return f"查询失败：{error.message}"
        blocks: list[str] = []
        for producer, works in list(zip(producers, groups, strict=True))[:_MAX_ITEMS]:
            lines = producer_lines(producer)
            titles = [f"《{vn.display_title}》" for vn in works[:6]]
            if titles:
                lines.append(f"代表作：{'、'.join(titles)}")
            blocks.append(_block(producer.display_name, lines))
        return _wrap(CommandType.PRODUCER, blocks)


@dataclass
class DiscoverTool(_AtelierTool):
    """Only public constraints are sent to the model, never the user's Playnite shelf."""

    async def call(self, context: ContextWrapper, **kwargs: Any) -> ToolExecResult:
        raw = self._keyword(kwargs)
        if not raw:
            return "请提供筛选条件，例如 简中 校园 8小时内 -恐怖。"
        try:
            query = await self.runtime.discovery.parse(raw)
            items, unknown = await self.runtime.discovery.select(query, set())
        except Tips as error:
            return f"查询失败：{error.message}"
        blocks = [
            _block(f"《{item.vn.display_title}》 · {item.vn.id}", item.reasons) for item in items
        ]
        if query.minutes and unknown:
            blocks.append(f"{unknown} 部时长未知，未入选。")
        if not items:
            return "没有满足全部条件的公开记录，不要推测汉化或平台。"
        return _wrap(CommandType.VN, ["依照 VNDB 公开资料 · " + query.label, *blocks])


@dataclass
class ReleaseTool(_AtelierTool):
    async def call(self, context: ContextWrapper, **kwargs: Any) -> ToolExecResult:
        args = self._keyword(kwargs).split(maxsplit=1)
        if not args or not args[0].startswith("v") or not DIRECT.fullmatch(args[0]):
            return "请填写 VNDB 作品编号和版本条件，例如 v4 官中 Windows。"
        try:
            rule = Rule.parse(args[1] if len(args) > 1 else "中文")
            rows = await self.runtime.releases.select(args[0], rule)
        except Tips as error:
            return f"查询失败：{error.message}"
        if not rows:
            return "VNDB 没有相符的发行记录。不能据此认定存在可玩的版本。"
        return _wrap(
            CommandType.VN,
            [
                f"{args[0]} · {rule.label} · 共 {len(rows)} 条记录，仅列前 10 条，不代表当前可购买。",
                *(f"{r['id']}  {describe(r)}  {stamp_label(r['released'])}" for r in rows[:10]),
            ],
        )


TOOL_NAMES: tuple[str, ...] = (
    "vn_atelier_search_vn",
    "vn_atelier_search_character",
    "vn_atelier_search_producer",
    "vn_atelier_search_bangumi",
    "vn_atelier_discover",
    "vn_atelier_releases",
)


def build_tools(runtime: Any) -> list[FunctionTool]:
    """构造工具实例并注入运行时依赖。"""
    specs = (
        (
            SearchVnTool,
            TOOL_NAMES[0],
            (
                "优先在 Bangumi 检索游戏，失败或无结果时回退 VNDB，返回注明来源与量纲的评分、发售日、"
                "制作方、游玩时长与多语言标题。需要作品客观资料时使用。"
            ),
        ),
        (
            SearchCharacterTool,
            TOOL_NAMES[1],
            (
                "在 VNDB 上按名称检索视觉小说角色，返回别称、生日、出场作品与身体数据。"
                "需要角色资料时使用。"
            ),
        ),
        (
            SearchProducerTool,
            TOOL_NAMES[2],
            "在 VNDB 上按名称检索视觉小说厂商 / 社团，返回类型、文本语言与代表作列表。",
        ),
        (
            SearchBangumiTool,
            TOOL_NAMES[3],
            "读取 Bangumi 游戏的评分（10分制）、评价人数、游戏排名、发售日和制作数据。keyword 可为名称、条目ID或 bgm.tv 条目链接。不能用动漫条目的评分代替游戏评分。",
        ),
        (
            DiscoverTool,
            TOOL_NAMES[4],
            "筛选最多三部视觉小说。keyword 示例 简中 Windows 校园 8小时内 -恐怖。依据公开资料，不访问个人记录。",
        ),
        (
            ReleaseTool,
            TOOL_NAMES[5],
            "按同一发行记录核实中文、平台、补丁和发行日期。keyword 传 VNDB 作品编号及条件，如 v4 简中 Windows。不得推测未收录版本。",
        ),
    )
    tools: list[FunctionTool] = []
    for factory, name, description in specs:
        tool = factory(name=name, description=description, parameters=_KEYWORD_SCHEMA)
        tool.runtime = runtime
        tools.append(tool)
    return tools
