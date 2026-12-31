"""Per-target schedules, independent build pipelines and a durable delivery ledger."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from typing import Any

from astrbot.api import logger
from astrbot.api import message_components as comp
from astrbot.api.event import MessageChain

from .command.base import dossier, section
from .command.daily import DailyDigest
from .service.choices import Sheet
from .service.output import fallback_card, note, onebot
from .service.releases import describe, stamp_label
from .service.renderer import Renderer
from .types import Layout, NoResultException, Theme

COLUMNS = ("anniversary", "birthday", "calendar", "new")
NAMES = {
    "anniversary": "发售纪念",
    "birthday": "生日精选",
    "calendar": "今日清单",
    "new": "今日新作",
    "digest": "早报摘要",
}


@dataclass(frozen=True)
class Policy:
    time: str
    columns: tuple[str, ...]
    count: int = 0
    short: bool = False
    theme: str = ""
    translate: bool = True
    exclude: tuple[str, ...] = ()

    @classmethod
    def default(cls, settings):
        s = settings.schedule
        columns = []
        if s.featured:
            columns += ["anniversary", "birthday"]
        if s.calendar:
            columns.append("calendar")
        if s.new_releases:
            columns.append("new")
        return cls(s.push_time, tuple(columns))

    @classmethod
    def parse(cls, data: dict):
        if not isinstance(data, dict) or not re.fullmatch(
            r"(?:[01]\d|2[0-3]):[0-5]\d", str(data.get("time", ""))
        ):
            raise ValueError("推送时间应为 24 小时制 HH:MM")
        count = data.get("count", 0)
        if type(count) is not int or not 0 <= count <= 24:
            raise ValueError("每栏上限应为 0 至 24")
        columns = data.get("columns", [])
        if not isinstance(columns, list) or any(c not in COLUMNS for c in columns):
            raise ValueError("未知栏目")
        theme = data.get("theme", "")
        if theme and theme not in {t.value for t in Theme}:
            raise ValueError("未知主题")
        exclude = data.get("exclude", [])
        if (
            not isinstance(exclude, list)
            or len(exclude) > 40
            or any(not isinstance(v, str) or len(v) > 60 for v in exclude)
        ):
            raise ValueError("请使用不超过 40 个排除关键词")
        return cls(
            data["time"],
            tuple(c for c in COLUMNS if c in columns),
            count,
            data.get("short") is True,
            theme or "",
            data.get("translate", True) is True,
            tuple(v.strip() for v in exclude if v.strip()),
        )

    @property
    def sections(self):
        return ("digest",) if self.short and self.columns else self.columns


@dataclass
class Frame:
    image: Any
    sheet: Sheet | None = None
    fallback: bool = False


class Edition(DailyDigest):
    """One copy of the mutable display settings per policy, sharing only public clients."""

    def __init__(self, runtime, policy):
        rt = copy.copy(runtime)
        settings = rt.settings = copy.deepcopy(runtime.settings)
        self.policy = policy
        self._birthday_ids = set()
        if policy.theme:
            settings.render.theme = Theme(policy.theme)
        if policy.exclude:
            settings.content_filter.exclude_keywords += policy.exclude
        if policy.count:
            s = settings.schedule
            s.anniversary_count = s.birthday_count = s.new_release_count = policy.count
        rt.renderer = Renderer(settings, rt.resources)
        super().__init__(rt)

    async def render(self, layout, data, *, options=None):
        if self.policy.translate:
            data = await self.runtime.translator.apply(data)
        data, sheet = self.runtime.choices.prepare(data)
        try:
            url = await asyncio.wait_for(super().render(layout, data, options=options), 50)
            image = (
                comp.Image.fromURL(url)
                if url.startswith("http")
                else comp.Image.fromFileSystem(url)
            )
            return Frame(image, sheet)
        except Exception as error:
            logger.warning("[Gal工房] 早报改用本地图片（%s）", type(error).__name__)
            return Frame(await fallback_card(self.runtime.renderer, data, "今日简讯"), sheet, True)

    async def summary(self, date, stamp):
        s = self.settings.schedule
        s.anniversary_count = s.birthday_count = 1
        s.new_release_count = min(3, s.new_release_count)
        columns = self.policy.columns
        kinds = set()
        if "calendar" in columns or "anniversary" in columns:
            kinds.add("anniversaries")
        if "calendar" in columns or "birthday" in columns:
            kinds.add("birthdays")
        calls = []
        if kinds:
            calls.append(self.calendar_data(date, stamp, kinds=kinds))
        if "new" in columns:
            calls.append(self.new_release_data(date, stamp))
        results = await asyncio.gather(*calls, return_exceptions=True)
        groups = []
        for obj in results:
            if isinstance(obj, asyncio.CancelledError):
                raise obj
            if not isinstance(obj, dict):
                continue
            for part in obj["sections"]:
                kind = part["kind"]
                cards = part.get("cards", [])
                for c in cards:
                    c["desc"] = [x for x in c.get("desc", []) if not x.startswith("http")][:2]
                    c.pop("ratings", None)
                title = {
                    "anniversaries": "今天的纪念日",
                    "birthdays": "今日寿星",
                    "releases": "新作初见",
                }[kind]
                groups.append(section(text=(title,), cards=cards))
        if not groups:
            if any(isinstance(v, Exception) for v in results):
                raise RuntimeError("summary unavailable")
            return None
        return await self.render(
            Layout.DOSSIER,
            dossier(
                sections=groups,
                title="早安，今天读什么？",
                subtitle=stamp,
                notes=["工房 今日 清单  ·  工房 今日 新作  ·  引用图片回复「想玩 1」"],
            ),
        )

    async def make(self, column, day):
        date = day.split("-")
        stamp = f"{date[0]}年{int(date[1])}月{int(date[2])}日"
        builder = {
            "anniversary": self._build_event_vn,
            "birthday": self._build_event_cha,
            "calendar": self._build_calendar,
            "new": self._build_new_releases,
            "digest": self.summary,
        }[column]
        try:
            return await builder(date, stamp)
        except NoResultException:
            # 精选查询用异常表示当天没有符合筛选条件的作品或角色。
            return None


class Publisher:
    def __init__(self, runtime, context):
        self.runtime = runtime
        self.context = context
        self.db = runtime.db
        self.render_limit = asyncio.Semaphore(4)
        self.send_limit = asyncio.Semaphore(6)
        self.active = set()

    def start(self, coro):
        task = asyncio.create_task(coro)
        self.active.add(task)

        def finished(job):
            self.active.discard(job)
            if not job.cancelled() and job.exception():
                logger.error("[Gal工房] 后台任务失败（%s）", type(job.exception()).__name__)

        task.add_done_callback(finished)

    async def terminate(self):
        pending = list(self.active)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def new_subscription(self, target):
        policy = replace(Policy.default(self.runtime.settings), short=True)
        if target not in await self.policies():
            await self.save(target, policy)

    async def policies(self):
        rows = await self.db.query("SELECT * FROM policies")
        return {r["target"]: Policy.parse(json.loads(r["policy"])) for r in rows}

    async def save(self, target, policy: Policy | None):
        if policy is None:
            await self.db.execute("DELETE FROM policies WHERE target=?", target)
        else:
            await self.db.execute(
                "INSERT OR REPLACE INTO policies VALUES(?,?)",
                target,
                json.dumps(asdict(policy), ensure_ascii=False),
            )

    async def send(self, target: str, frame: Frame):
        async with self.send_limit:
            chain = MessageChain([frame.image])
            platform, kind, group = target.split(":", 2)
            adapter = (
                self.context.get_platform_inst(platform)
                if hasattr(self.context, "get_platform_inst")
                else None
            )
            mid = ""
            if (
                adapter
                and adapter.meta().name == "aiocqhttp"
                and kind == "GroupMessage"
                and group.isdigit()
                and getattr(adapter, "bot", None)
            ):
                mid = await onebot(adapter.bot, group, chain)
            elif not await self.context.send_message(target, chain):
                raise RuntimeError("adapter returned false")
            self.runtime.choices.register(target, "", frame.sheet, mid)

    async def notify(self, watch, rows):
        text = [f"{watch['title']} · {watch['rule']}"]
        text.extend(f"{r['id']}  {describe(r)}\n{stamp_label(r['released'])}" for r in rows[:8])
        text.append(f"工房 版本 {watch['ref']}   /   工房 取消关注 {watch['ref']}")
        await asyncio.wait_for(
            self.send(watch["target"], Frame(await note("\n\n".join(text), "版本有更新"))), 55
        )

    async def tick(self):
        now = datetime.now()
        minute = now.strftime("%H:%M")
        policies = await self.policies()
        default = Policy.default(self.runtime.settings)
        tasks = []
        if minute == default.time or any(p.time == minute for p in policies.values()):
            tasks.append(self.run(minute=minute))
        if minute == "12:00":
            tasks.append(self.runtime.releases.check(self.notify))
        if minute == "03:20":
            await self.db.execute("DELETE FROM deliveries WHERE day<date('now','-90 days')")
            await self.db.execute("DELETE FROM metrics WHERE day<date('now','-90 days')")
        if tasks:
            await asyncio.gather(*tasks)

    async def _claim(self, day, target, column, retry):
        now = time.time()
        if retry:
            return await self.db.execute(
                """UPDATE deliveries SET state='building',started=?,ready=NULL,attempted=NULL,
                finished=NULL,error=NULL,tries=tries+1 WHERE day=? AND target=? AND section=?
                AND (state='failed' OR (state IN ('building','sending') AND started<?))""",
                now,
                day,
                target,
                column,
                now - 600,
            )
        return await self.db.execute(
            "INSERT OR IGNORE INTO deliveries(day,target,section,state,started) VALUES(?,?,?,'building',?)",
            day,
            target,
            column,
            now,
        )

    async def _finish(self, key, state, err=""):
        await self.db.execute(
            "UPDATE deliveries SET state=?,finished=?,error=? WHERE day=? AND target=? AND section=?",
            state,
            time.time(),
            err,
            *key,
        )

    async def _deliver(self, key, frame, ready):
        await self.db.execute(
            """UPDATE deliveries SET ready=?,attempted=?,state='sending'
            WHERE day=? AND target=? AND section=?""",
            ready,
            time.time(),
            *key,
        )
        try:
            await asyncio.wait_for(self.send(key[1], frame), 75)
        except Exception as error:
            await self._finish(key, "failed", type(error).__name__)
            logger.warning(
                "[Gal工房] %s 发送未确认（%s），可在管理页核对后单独补发",
                NAMES[key[2]],
                type(error).__name__,
            )
        else:
            await self._finish(key, "sent", "本地图" if frame.fallback else "")
            logger.info(
                "[Gal工房] %s 适配器调用成功，分发耗时 %.1f 秒", NAMES[key[2]], time.time() - ready
            )

    async def _group(self, day, policy, targets, only):
        edition = Edition(self.runtime, policy)
        birthday_ready = asyncio.Event()
        columns = [only] if only else list(policy.sections)
        if "birthday" not in columns:
            birthday_ready.set()

        async def process(col):
            keys = []
            try:
                for target in targets:
                    if await self._claim(day, target, col, bool(only)):
                        keys.append((day, target, col))
                if not keys:
                    return
                if col == "calendar":
                    await birthday_ready.wait()
                async with self.render_limit:
                    frame = await asyncio.wait_for(edition.make(col, day), 140)
                ready = time.time()
            except Exception as error:
                for key in keys:
                    await self._finish(key, "failed", type(error).__name__)
                logger.warning("[Gal工房] %s 生成失败（%s）", NAMES[col], type(error).__name__)
                return
            finally:
                if col == "birthday":
                    birthday_ready.set()
            if not frame:
                for key in keys:
                    await self._finish(key, "empty")
                return
            logger.info("[Gal工房] %s 已生成，立即分发给 %s 个目标", NAMES[col], len(keys))
            await asyncio.gather(*(self._deliver(key, frame, ready) for key in keys))

        await asyncio.gather(*(process(column) for column in columns))

    async def run(self, *, minute="", target="", only=""):
        day = datetime.now().date().isoformat()
        targets = await self.runtime.subscription.targets()
        if not targets:
            logger.info("[Gal工房] 没有推送目标，跳过本次每日推送（未查询内容）")
            return
        if only and (only not in NAMES or target not in targets):
            raise ValueError("此会话已退订或栏目不存在。")
        rules = await self.policies()
        fallback = Policy.default(self.runtime.settings)
        groups = defaultdict(list)
        for current in targets:
            if target and current != target:
                continue
            rule = rules.get(current, fallback)
            if minute and rule.time != minute:
                continue
            if only and only not in rule.sections:
                raise ValueError("该栏目已关闭，请先核对推送设置。")
            groups[rule].append(current)
        started = time.time()
        await asyncio.gather(
            *(self._group(day, policy, group, only) for policy, group in groups.items())
        )
        if groups:
            logger.info("[Gal工房] 本轮每日推送处理完成，耗时 %.1f 秒", time.time() - started)
