"""资源推荐：工房 标签 <标签...>。

交互形态是「带提示的单图 → 用户回【换一个】继续 / 回【结束】收尾」。
为了让「换一个」几乎不用等，这里跑一个生产者协程在后台预渲染若干张图，
消费侧只从就绪队列里取。

与上游的差异：
* 生产协程在指令结束时一定会被 cancel，不再有悬挂任务。
* 生产侧异常不会淹没在后台，而是通过 stop_info 反馈给用户。
* 就绪队列满时生产侧会真正挂起等待，而不是空转轮询。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from astrbot.api import logger
from astrbot.api.event import MessageEventResult
from astrbot.api.util import SessionController, session_waiter

from ..service.choices import Sheet
from ..service.output import deliver_reply, prompt
from ..types import (
    CacheGroup,
    CommandType,
    Layout,
    RecommendSession,
    Tips,
    TouchGalResponse,
)
from ..utils import (
    SenderSessionFilter,
    brief,
    paragraphs,
    parse_touchgal_details_async,
    plain_markup,
    search_lines,
)
from ..utils.bangumi import match_lines, rating_data
from .actions import ActionCommand
from .base import BaseCommand, feature

_LOG = "[Gal工房]"

_NEXT_WORDS = frozenset({"换一个", "换一张", "下一个", "next"})
_STOP_WORDS = frozenset({"结束", "停止", "退出", "stop"})


class RecommendCommand(BaseCommand):
    command = CommandType.RECOMMEND

    # -- 渲染单个候选 ------------------------------------------------------- #

    async def _render_one(self, item: TouchGalResponse) -> tuple[str, Sheet | None]:
        html = await self.runtime.touchgal.request_html(item.uniqueId)
        details = await parse_touchgal_details_async(html)
        match = await self.touchgal_match(details)
        subject = match.subject
        third = details.third_info
        ref = (
            third[1].lower()
            if len(third) >= 2 and third[0].lower().startswith("vndb")
            else (subject.vndb_id or f"b{subject.id}")
            if subject
            else ""
        )
        data = feature(
            ref=ref,
            main_image=await self.cover(subject.cover, CacheGroup.BANGUMI)
            if subject and subject.cover
            else await self.cover(item.banner, CacheGroup.TOUCHGAL),
            subtitle=subject.display_title if subject else item.name or details.title,
            info=[*match_lines(match), *search_lines(item, ignore_name=True)],
            ratings=rating_data(subject),
            title="标签推荐",
            desc=paragraphs(plain_markup(subject.summary))[:12]
            if subject and subject.summary
            else paragraphs(details.description),
            previews=await self.covers(details.previews, CacheGroup.TOUCHGAL),
        )
        data.setdefault("info", []).insert(0, self._tips())
        data, sheet = self.runtime.choices.prepare(data)
        return await self.render(Layout.FEATURE, data), sheet

    # -- 生产者 ------------------------------------------------------------- #

    async def _produce(self, session: RecommendSession, per_page: int) -> None:
        """后台预渲染，直到候选耗尽或被取消。"""
        cache_size = self.settings.recommend.cache_size
        try:
            while True:
                if session.handled >= session.total and not session.pending:
                    break
                if len(session.ready) > cache_size:
                    session.use_signal.clear()
                    await session.use_signal.wait()
                    continue
                if not session.pending:
                    page = session.handled // per_page + 1
                    results, _ = await self.runtime.touchgal.request_vn_by_search(
                        self.command,
                        session.keyword,
                        search_in_alias=False,
                        search_in_tag=True,
                        limit=per_page,
                        page=page,
                    )
                    if not results:
                        break
                    session.pending.extend(results)

                item = session.pending.pop(0)
                session.handled += 1
                try:
                    url = await self._render_one(item)
                except Tips as error:
                    logger.debug("%s 跳过候选 %s：%s", _LOG, item.uniqueId, error.message)
                    continue
                session.ready.append(url)
                session.ready_signal.set()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            session.stop_info = brief(error)
            logger.warning("%s 推荐预取中断：%s（%s）", _LOG, session.stop_info, session.snapshot())
        finally:
            session.stop_signal.set()

    # -- 消费者 ------------------------------------------------------------- #

    @staticmethod
    async def _next(session: RecommendSession) -> tuple[str, Sheet | None]:
        """取下一张就绪图片；没有更多结果时抛 Tips。"""
        while True:
            if session.ready:
                url = session.ready.pop(0)
                if not session.ready:
                    session.ready_signal.clear()
                session.use_signal.set()
                return url
            if session.stop_signal.is_set():
                raise Tips(session.stop_info or "没有更多符合条件的作品了。")

            waiters = [
                asyncio.create_task(session.ready_signal.wait()),
                asyncio.create_task(session.stop_signal.wait()),
            ]
            try:
                await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in waiters:
                    task.cancel()

    # -- 主流程 ------------------------------------------------------------- #

    def _tips(self) -> str:
        return f"回复「换一个」继续，或「结束」退出 · 等待 {self.settings.basic.session_timeout} 秒"

    async def _fallback(self, keyword: str):
        alternate = ActionCommand(self.runtime, self.event)
        async for result in alternate.execute("推荐 " + keyword):
            self.sheet = alternate.sheet
            yield result

    async def execute(self, value: str) -> AsyncIterator[MessageEventResult]:
        keyword = self.require(value)
        per_page = max(1, self.settings.recommend.cache_size * 3)

        try:
            if not self.settings.basic.resources:
                raise Tips("资源查询已关闭")
            results, total = await self.runtime.touchgal.request_vn_by_search(
                self.command,
                keyword,
                search_in_alias=False,
                search_in_tag=True,
                limit=per_page,
                page=1,
            )
        except Tips:
            async for result in self._fallback(keyword):
                yield result
            return
        session = RecommendSession(pending=list(results), total=total, keyword=keyword)
        task = asyncio.create_task(self._produce(session, per_page))
        try:
            try:
                url, self.sheet = await self._next(session)
            except Tips:
                async for result in self._fallback(keyword):
                    yield result
                return
            yield self.event.image_result(url)
            await self._interact(session)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _interact(self, session: RecommendSession) -> None:
        """会话循环。超时静默结束，用户说【结束】则收尾。"""
        timeout = self.settings.basic.session_timeout

        @session_waiter(timeout=timeout)
        async def waiter(controller: SessionController, event) -> None:
            controller.keep(timeout, True)
            message = (event.message_str or "").strip()
            if message in _STOP_WORDS:
                await prompt(event, "已结束本次推荐。")
                controller.stop()
                return
            if message not in _NEXT_WORDS:
                return
            try:
                url, sheet = await self._next(session)
            except Tips as error:
                await prompt(event, error.message)
                controller.stop()
                return
            result = await deliver_reply(self.runtime, event, event.image_result(url), sheet)
            if result is not None:
                await event.send(result)

        try:
            await waiter(self.event, session_filter=SenderSessionFilter())
        except TimeoutError:
            return
