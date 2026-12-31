"""帮助卡：工房 帮助。

指令表写在这里而不是散落在各处，新增指令时只改一个地方。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from astrbot.api.event import MessageEventResult

from ..types import THEME_LABELS, CommandType
from .base import BaseCommand, group, panel, row

_SEARCH = (
    ("工房 作品 <关键词>", "优先 Bangumi 游戏检索，失败或无结果时回退 VNDB"),
    ("工房 BGM <关键词/ID/链接>", "Bangumi 游戏查询；精确详情含评分分布与制作信息"),
    ("工房 BGM排行 [年份] [标签]", "Bangumi 游戏评分榜，受评价人数门槛限制"),
    ("工房 角色 <关键词>", "按名称检索角色档案"),
    ("工房 厂商 <关键词>", "检索会社，并列出其代表作"),
    ("工房 ID <v17/c123/p45>", "用 VNDB ID 精确查询，作品会附中文简介"),
    ("工房 排行 [年份] [标签]", "默认 Bangumi 游戏评分榜；关闭 Bangumi 后使用 VNDB"),
    ("工房 VNDB排行 [年份] [标签]", "使用 VNDB 贝叶斯评分出榜"),
)

_DISCOVER = (
    ("工房 找 <作品名>", "按完整标题检索最多三部作品，回复「看 1」展开"),
    ("工房 随机", "随机抽一部作品，附简介与游戏截图"),
    ("工房 找 简中 校园 8小时内 -恐怖", "筛选三部候选，支持「类似 2」「更短」「换一批」"),
    ("工房 标签 <标签...>", "按资源标签连续推荐，回「换一个」继续"),
    ("工房 简讯 [月-日]", "当天有哪些作品发售纪念日、哪些角色生日"),
    ("工房 新作", "今日首次发售的视觉小说，优先 Bangumi 资料与评分"),
    ("工房 出处 [图片]", "按图识别角色出处，支持直接发图或引用图片"),
    ("工房 下载 <ID/关键词>", "查询 TouchGal 上的资源链接"),
)

_PERSONAL = (
    ("工房 看 1 / 想玩 1", "按本次查询序号操作，引用图片可省略「工房」"),
    ("工房 版本 1 简中", "核对发行平台、语言、补丁和机翻标记"),
    ("工房 关注 1 官中", "追踪发行变化。支持取消关注、静默、恢复提醒"),
    ("工房 游戏库 [状态或关键词] [页码]", "管理想玩、在玩、玩过、搁置、弃坑，跟随可恢复本地状态"),
    ("工房 最近 / 时长 / 本周", "查看 Playnite 最近活动和本周新增时长"),
    ("工房 挑一部", "从自己的想玩清单里抽取一部"),
    ("工房 收藏 <编号或序号>", "加入个人收藏夹"),
    ("工房 取消收藏 <条目编号>", "从收藏夹移除"),
    ("工房 清单", "查看个人收藏夹"),
)

_ADMIN = (
    ("工房 主题 [名称]", "切换卡片主题并写回配置"),
    ("工房 缓存 [清理]", "查看或清理图片缓存"),
    ("工房 推送 开启/关闭", "订阅或退订本会话的每日简讯"),
)


class HelpCommand(BaseCommand):
    command = CommandType.HELP

    async def execute(self, value: str) -> AsyncIterator[MessageEventResult]:
        themes = " / ".join(THEME_LABELS.values())
        data = panel(
            groups=[
                group("检索", [row(name, desc) for name, desc in _SEARCH]),
                group("发现", [row(name, desc) for name, desc in _DISCOVER]),
                group("个人", [row(name, desc) for name, desc in _PERSONAL]),
                group("管理员", [row(name, desc) for name, desc in _ADMIN]),
            ],
            title="Gal工房",
            subtitle="主指令 工房，也可用 vna / gal工房",
            notes=(
                f"可选主题：{themes}",
                "数据来源：Bangumi（优先资料与评分）· VNDB（纪念日与角色）· TouchGal（资源）· AnimeTrace（识图）",
                "Bangumi 为 10 分制，VNDB 为 100 分制，两站评分不混算。BGM 只查询游戏条目。",
                "方括号表示可省略参数，尖括号表示必填参数。",
            ),
        )
        yield await self.picture(data)
