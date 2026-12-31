"""Gal工房（astrbot_plugin_vn_atelier）插件入口。

这个文件只做三件事：

1. 生命周期 —— 建立 / 释放 AtelierRuntime，注册 / 注销定时任务与 LLM 工具；
2. 指令映射 —— 把 AstrBot 的指令装饰器映射到 core.command 里的处理器类；
3. 异常收敛 —— 所有子指令共用同一个分发器，业务代码只管抛异常。

真正的业务逻辑都在 core/ 下，见 core/__init__.py 的分层说明。
"""

# 兼容旧版 AstrBot 的指令解析器。GreedyStr 必须以实际类型传给注册器。
import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageEventResult, filter
from astrbot.api.star import Context, Star, StarTools
from astrbot.core.star.filter.command import GreedyStr

from .core.command import (
    BangumiCommand,
    BangumiRankingCommand,
    CacheCommand,
    CharacterCommand,
    CollectAddCommand,
    CollectListCommand,
    CollectRemoveCommand,
    DownloadCommand,
    EventCommand,
    FindCommand,
    HelpCommand,
    NewReleasesCommand,
    ProducerCommand,
    PushCommand,
    RandomCommand,
    RankingCommand,
    RecommendCommand,
    ThemeCommand,
    VnCommand,
    VndbIdCommand,
)
from .core.command.actions import ACTIONS, QUICK, ActionCommand
from .core.dispatch import Publisher
from .core.runtime import AtelierRuntime
from .core.service import TOOL_NAMES, build_tools
from .core.service.output import deliver_reply, is_qq, text_result
from .core.types import EarlyReturn, Tips
from .core.utils import brief
from .core.webui import Dashboard

_LOG = "[Gal工房]"
_PLUGIN_NAME = "astrbot_plugin_vn_atelier"
_JOB_NAME = "vn_atelier:daily_digest"

_NOT_READY = "插件还没初始化完成，请稍后再试。"
_CRASHED = "出了点意外，指令没能执行完。详细原因已写进 AstrBot 日志。"


class VnAtelierPlugin(Star):
    """Gal工房。"""

    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config
        self.runtime: AtelierRuntime | None = None
        self._job_ids: list[str] = []
        self.dashboard: Dashboard | None = None
        self._tools_registered = False

    # -- 生命周期 ---------------------------------------------------------- #

    async def initialize(self) -> None:
        """建立运行时、定时任务与 LLM 工具。"""
        runtime = AtelierRuntime(
            self.config,
            self,
            StarTools.get_data_dir(_PLUGIN_NAME),
            Path(__file__).parent / "resources",
        )
        await runtime.initialize()
        self.runtime = runtime
        runtime.publisher = Publisher(runtime, self.context)
        self.dashboard = Dashboard(runtime, self.context)
        self.dashboard.register()

        if runtime.settings.basic.clean_on_restart:
            removed, freed = await runtime.cache.sweep()
            logger.info("%s 启动清理：删除 %s 个缓存文件，释放 %s 字节", _LOG, removed, freed)

        await self._register_job()
        self._register_tools()
        logger.info("%s 已就绪，主指令「工房」，发送「工房 帮助」查看指令表", _LOG)

    async def terminate(self) -> None:
        """卸载 / 停用插件时释放全部资源。"""
        await self._remove_jobs(self._job_ids)
        self._job_ids.clear()
        self._unregister_tools()
        if self.dashboard:
            self.dashboard.close()
            self.dashboard = None
        if self.runtime is not None:
            await self.runtime.terminate()
            self.runtime = None
        logger.info("%s 已卸载", _LOG)

    # -- 定时任务 ---------------------------------------------------------- #

    @property
    def _cron(self) -> Any | None:
        """cron_manager 在部分部署形态下可能尚未装配，取不到就跳过定时功能。"""
        return getattr(self.context, "cron_manager", None)

    async def _remove_jobs(self, job_ids: list[str]) -> None:
        manager = self._cron
        if manager is None:
            return
        for job_id in job_ids:
            try:
                await manager.delete_job(job_id)
            except Exception as error:
                logger.warning("%s 删除定时任务 %s 失败：%s", _LOG, job_id, error)

    async def _register_job(self) -> None:
        """注册每日简讯任务。

        add_basic_job 每次调用都会分配一个新的 job_id，热重载若不先清掉同名
        旧任务，就会出现「一天推送好几遍」。所以这里先按任务名去重。
        """
        runtime = self.runtime
        manager = self._cron
        if runtime is None:
            return
        if manager is None:
            logger.warning("%s 定时任务模块不可用，未注册每日推送；手动查询仍可使用", _LOG)
            return

        try:
            existing = await manager.list_jobs(job_type="basic")
            stale = [job.job_id for job in existing if getattr(job, "name", "") == _JOB_NAME]
            await self._remove_jobs(stale)
        except Exception as error:
            logger.warning("%s 清理旧定时任务失败：%s", _LOG, error)

        try:
            job = await manager.add_basic_job(
                name=_JOB_NAME,
                cron_expression="* * * * *",
                handler=self._push_today,
                description="Gal工房 · 分会话简讯时间与版本提醒",
                enabled=True,
                persistent=False,
            )
        except Exception as error:
            logger.error("%s 注册每日简讯任务失败：%s", _LOG, error)
            return
        self._job_ids.append(job.job_id)
        logger.info(
            "%s 已注册分会话推送与版本检查，默认时间 %s", _LOG, runtime.settings.schedule.push_time
        )

    async def _push_today(self) -> None:
        if self.runtime:
            self.runtime.publisher.start(self.runtime.publisher.tick())

    # -- LLM 工具 ---------------------------------------------------------- #

    def _register_tools(self) -> None:
        runtime = self.runtime
        if runtime is None or not runtime.settings.limit.enable_llm_tools:
            return
        try:
            self.context.add_llm_tools(*build_tools(runtime))
        except Exception as error:
            logger.warning("%s 注册 LLM 工具失败：%s", _LOG, error)
            return
        self._tools_registered = True
        logger.info("%s 已注册 %s 个 LLM 工具", _LOG, len(TOOL_NAMES))

    def _unregister_tools(self) -> None:
        if not self._tools_registered:
            return
        for name in TOOL_NAMES:
            try:
                self.context.unregister_llm_tool(name)
            except Exception as error:
                logger.warning("%s 注销 LLM 工具 %s 失败：%s", _LOG, name, error)
        self._tools_registered = False

    # -- 统一分发 ---------------------------------------------------------- #

    async def _run(
        self,
        event: AstrMessageEvent,
        factory: Any,
        value: str = "",
    ) -> AsyncIterator[MessageEventResult]:
        """执行一条子指令，并把异常收敛成用户可读的提示。

        异常必须在这个生成器内部处理完：如果改成「调用一个返回
        MessageEventResult 的辅助函数」，处理器中途 yield 过的内容就会与
        错误提示错位。
        """
        runtime = self.runtime
        if runtime is None:
            yield await text_result(event, _NOT_READY)
            return

        try:
            if factory.cooldown:
                runtime.cooldown.check(f"{event.unified_msg_origin}::{event.get_sender_id()}")
            command = factory(runtime, event)
            async for result in command.execute(value):
                sheet = command.sheet
                command.sheet = None
                reply = await deliver_reply(runtime, event, result, sheet)
                if sheet:
                    await runtime.db.count("sheets")
                if reply is not None:
                    yield reply
        except EarlyReturn:
            # 处理器已经自己发过消息（会话式交互），不需要再补一条。
            return
        except Tips as error:
            yield await text_result(event, brief(error))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("%s 指令 %s 执行失败", _LOG, factory.__name__)
            yield await text_result(event, _CRASHED)

    # -- 指令 -------------------------------------------------------------- #

    @filter.command_group("工房", alias={"vna", "VNA", "gal工房"})
    async def atelier(self, event: AstrMessageEvent):
        """Gal工房主指令，发送「工房 帮助」查看全部子指令。"""

    @atelier.command("看", alias=ACTIONS - {"看"})
    async def follow_up(self, event: AstrMessageEvent, value: GreedyStr):
        """按编号继续查看、标记、推荐、查版本、设置提醒或查看个人库。"""
        tokens = event.get_message_str().strip().split()
        if len(tokens) < 2 or tokens[1] not in ACTIONS:
            return
        async for result in self._run(event, ActionCommand, tokens[1] + " " + str(value)):
            yield result

    @filter.event_message_type(filter.EventMessageType.ALL, priority=10)
    async def quoted_choice(self, event: AstrMessageEvent):
        """只处理明确引用本插件卡片的短回复，不监听普通群聊数字。"""
        if self.runtime is None or not is_qq(event):
            return
        match = QUICK.fullmatch(event.get_message_str().strip())
        if not match or not self.runtime.choices.lookup(event, require_quote=True):
            return
        # AstrBot short-circuits its reply stage on stop_event(). Send acknowledgements
        # before stopping propagation. Cards with receipts are sent by deliver_reply.
        try:
            async for result in self._run(event, ActionCommand, match[1] + " " + match[2].strip()):
                await event.send(result)
        finally:
            event.stop_event()

    @atelier.command("作品", alias={"游戏", "vn"})
    async def vn(self, event: AstrMessageEvent, keyword: GreedyStr):
        """按关键词检索视觉小说作品。"""
        async for result in self._run(event, VnCommand, keyword):
            yield result

    @atelier.command("BGM", alias={"bgm", "Bangumi", "bangumi", "评分"})
    async def bangumi(self, event: AstrMessageEvent, keyword: GreedyStr):
        """查询 Bangumi 游戏；支持关键词、条目 ID 和条目链接。"""
        async for result in self._run(event, BangumiCommand, keyword):
            yield result

    @atelier.command("BGM排行", alias={"bgm排行", "Bangumi排行", "bangumi排行"})
    async def bangumi_ranking(self, event: AstrMessageEvent, value: GreedyStr):
        """Bangumi 游戏评分榜，可筛选年份和标签。"""
        async for result in self._run(event, BangumiRankingCommand, value):
            yield result

    @atelier.command("角色", alias={"人物", "character"})
    async def character(self, event: AstrMessageEvent, keyword: GreedyStr):
        """按关键词检索视觉小说角色。"""
        async for result in self._run(event, CharacterCommand, keyword):
            yield result

    @atelier.command("厂商", alias={"作者", "producer"})
    async def producer(self, event: AstrMessageEvent, keyword: GreedyStr):
        """按关键词检索会社 / 社团，并列出代表作。"""
        async for result in self._run(event, ProducerCommand, keyword):
            yield result

    @atelier.command("ID", alias={"id"})
    async def vndb_id(self, event: AstrMessageEvent, keyword: str = ""):
        """用 VNDB ID 精确查询，例如 v17 / c123 / p45。"""
        async for result in self._run(event, VndbIdCommand, keyword):
            yield result

    @atelier.command("简讯", alias={"event", "今日"})
    async def event_of_day(self, event: AstrMessageEvent, date: GreedyStr):
        """查当天（或指定「月-日」）的发售纪念日与角色生日。"""
        name = str(date).strip()
        if name in {"清单", "新作"} and self.runtime:
            await self.runtime.db.count("digest_open")
        async for result in self._run(
            event,
            NewReleasesCommand if name == "新作" else EventCommand,
            "" if name == "清单" else name,
        ):
            yield result

    @atelier.command("新作", alias={"今日新作", "new"})
    async def new_releases(self, event: AstrMessageEvent):
        """查今日首次发售的视觉小说，资料优先 Bangumi，不设评分门槛。"""
        async for result in self._run(event, NewReleasesCommand):
            yield result

    @atelier.command("排行", alias={"榜单", "ranking"})
    async def ranking(self, event: AstrMessageEvent, condition: GreedyStr):
        """按 Bangumi 游戏评分出榜，可附年份与标签。"""
        factory = (
            BangumiRankingCommand
            if self.runtime and self.runtime.settings.bangumi.enabled
            else RankingCommand
        )
        async for result in self._run(event, factory, str(condition)):
            yield result

    @atelier.command("VNDB排行", alias={"vndb排行"})
    async def vndb_ranking(self, event: AstrMessageEvent, condition: GreedyStr):
        """明确使用 VNDB 贝叶斯评分出榜。"""
        async for result in self._run(event, RankingCommand, str(condition)):
            yield result

    @atelier.command("随机", alias={"random", "抽一部"})
    async def random_vn(self, event: AstrMessageEvent):
        """随机抽一部作品，附简介与游戏截图。"""
        async for result in self._run(event, RandomCommand):
            yield result

    @atelier.command("标签", alias={"资源推荐"})
    async def by_tags(self, event: AstrMessageEvent, tags: GreedyStr):
        """按 TouchGal 标签查询，站点不可用时尝试 VNDB。"""
        async for result in self._run(event, RecommendCommand, str(tags)):
            yield result

    @atelier.command("推荐", alias={"recommend"})
    async def recommend(self, event: AstrMessageEvent, tags: GreedyStr):
        """按标签、时长和版本推荐三部作品。"""
        async for result in self._run(event, ActionCommand, "推荐 " + str(tags)):
            yield result

    @atelier.command("下载", alias={"资源", "download"})
    async def download(self, event: AstrMessageEvent, the_id: GreedyStr):
        """查询 TouchGal 上的资源链接。"""
        async for result in self._run(event, DownloadCommand, the_id):
            yield result

    @atelier.command("出处", alias={"识别", "find"})
    async def find(self, event: AstrMessageEvent, url: str = ""):
        """按图识别角色出处，可直接发图、引用图片或给出图片链接。"""
        async for result in self._run(event, FindCommand, url):
            yield result

    @atelier.command("收藏", alias={"mark"})
    async def collect(self, event: AstrMessageEvent, keyword: str = ""):
        """把某个 VNDB ID 加入个人收藏夹。"""
        direct = keyword[:1].lower() in {"c", "p", "v"} and keyword[1:].isdigit()
        async for result in self._run(
            event,
            CollectAddCommand if direct else ActionCommand,
            keyword if direct else "收藏 " + keyword,
        ):
            yield result

    @atelier.command("取消收藏", alias={"unmark"})
    async def uncollect(self, event: AstrMessageEvent, keyword: str = ""):
        """把某个 VNDB ID 从个人收藏夹移除。"""
        async for result in self._run(event, CollectRemoveCommand, keyword):
            yield result

    @atelier.command("清单", alias={"收藏夹", "collection"})
    async def collection(self, event: AstrMessageEvent, keyword: str = ""):
        """查看个人收藏夹，发送「清单 清空」可清空。"""
        async for result in self._run(event, CollectListCommand, keyword):
            yield result

    @atelier.command("帮助", alias={"help", "菜单"})
    async def help_card(self, event: AstrMessageEvent):
        """展示全部子指令。"""
        async for result in self._run(event, HelpCommand):
            yield result

    @filter.permission_type(filter.PermissionType.ADMIN)
    @atelier.command("主题", alias={"theme"})
    async def theme(self, event: AstrMessageEvent, name: str = ""):
        """切换卡片配色并写回配置（管理员）。"""
        async for result in self._run(event, ThemeCommand, name):
            yield result

    @filter.permission_type(filter.PermissionType.ADMIN)
    @atelier.command("缓存", alias={"cache"})
    async def cache(self, event: AstrMessageEvent, action: str = ""):
        """查看或清理图片缓存（管理员）。"""
        async for result in self._run(event, CacheCommand, action):
            yield result

    @filter.permission_type(filter.PermissionType.ADMIN)
    @atelier.command("推送", alias={"subscribe"})
    async def push(self, event: AstrMessageEvent, action: str = ""):
        """订阅或退订本会话的每日简讯（管理员）。"""
        async for result in self._run(event, PushCommand, action):
            yield result
