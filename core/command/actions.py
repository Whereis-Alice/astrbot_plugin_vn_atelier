"""Follow-up actions for a numbered work or a direct catalogue ID."""

from __future__ import annotations

import asyncio
import random
import re
import time
from datetime import datetime, timezone

from ..service import CollectionEntry
from ..service.choices import DIRECT, Pick
from ..service.discovery import is_title
from ..service.library import STATES, duration, owner_of
from ..service.releases import Rule, describe, stamp_label
from ..types import CommandType, Layout, Tips
from .bangumi import BangumiCommand
from .base import BaseCommand, card, gallery, group, panel, row
from .vndb_id import VndbIdCommand

STATUS = {
    **{v: k for k, v in STATES.items() if k not in {"owned", "saved", "recorded"}},
    "跟随": "auto",
}
LIBRARY = {"游戏库", "时长", "本周", "最近", "挑一部", "关注列表"}
DISCOVER = {"找", "换一批", "更短", "类似"}
WATCH = {"关注", "取消关注", "静默", "恢复提醒"}
ACTIONS = {*STATUS, *LIBRARY, *DISCOVER, *WATCH, "版本", "看"}
QUICK = re.compile(
    r"^(想玩|看|在玩|玩过|搁置|弃坑|跟随|收藏|版本|关注|取消关注|静默|恢复提醒|类似|更短|换一批)\s*((?:\d{1,3})?(?:\s*(?:官中|简中|繁中|中文|补丁|Windows|Switch|非机翻)){0,4})$",
    re.I,
)
STATE_LABELS = {v: k for k, v in STATES.items()}


def _date(ts):
    return (
        datetime.fromtimestamp(ts, timezone.utc).astimezone().strftime("%m-%d %H:%M")
        if ts
        else "尚未启动"
    )


class ActionCommand(BaseCommand):
    command = CommandType.VN
    cooldown = False

    @property
    def owner(self):
        return self.runtime.library.binding.check(self.event)

    @property
    def target(self):
        return str(self.event.unified_msg_origin)

    async def _metadata(self, pick: Pick, *, need_vn=False) -> Pick:
        if pick.ref.startswith("l"):
            raise Tips("这部本地游戏还没有作品编号。可从工房管理页或 Playnite 右键菜单关联。")
        if pick.ref.startswith("b") and (need_vn or pick.title == pick.ref):
            subject = await self.runtime.bangumi.subject(int(pick.ref[1:]))
            if not subject:
                raise Tips("Bangumi 没有可显示的游戏资料。")
            if need_vn and not subject.vndb_id:
                raise Tips(
                    "Bangumi 资料未明确关联 VNDB。可先加入想玩，查版本时请直接指定 VNDB 编号。"
                )
            return Pick(subject.vndb_id or pick.ref, subject.display_title)
        if pick.ref.startswith("v") and pick.title == pick.ref:
            results = await self.runtime.vndb.request_by_id(CommandType.VN, pick.ref)
            if not results:
                raise Tips("没有找到这部作品。")
            return Pick(pick.ref, results[0].display_title)
        return pick

    async def _library(self, action, value):
        owner = self.owner
        await self.runtime.collection.migrate(owner)
        view = await self.runtime.library.read(owner)
        items = view["entries"]
        subtitle = f"共 {len(items)} 部   /   累计 {duration(view['seconds'])}   /   本周 {duration(sum(view['week']))}"
        name = {
            "游戏库": "个人游戏库",
            "最近": "最近游玩",
            "时长": "游玩时长",
            "本周": "本周手记",
            "挑一部": "从想玩中挑一部",
            "关注列表": "版本关注",
        }[action]
        keyword, _, last = value.rpartition(" ")
        if last.isdigit() and len(last) <= 4:
            page = max(1, int(last))
            value = keyword
        else:
            page = 1
        if action == "关注列表":
            items = await self.runtime.db.query(
                "SELECT ref,title,rule,muted FROM watches WHERE owner=? AND target=? ORDER BY title",
                owner,
                self.target,
            )
            subtitle = f"当前会话共 {len(items)} 条提醒"
        elif action == "挑一部":
            candidates = [r for r in items if r["status"] == "wish"]
            items = random.sample(candidates, 1) if candidates else []
        elif action == "本周":
            items = sorted((r for r in items if r["week"]), key=lambda r: r["week"], reverse=True)
            subtitle = f"{view['monday']} 起新增 {duration(sum(view['week']))} · 首次同步作基线"
        elif action in {"最近", "时长"}:
            key = "last" if action == "最近" else "seconds"
            items = sorted((r for r in items if r[key]), key=lambda r: r[key], reverse=True)
        if value in STATE_LABELS:
            items = [r for r in items if r.get("status") == STATE_LABELS[value]]
        elif value:
            items = [
                r
                for r in items
                if value.casefold() in r["title"].casefold()
                or value.lower() in {r["ref"], r.get("bgm")}
            ]
        groups = []
        for item in items[(page - 1) * 8 : page * 8]:
            if action == "关注列表":
                detail = item["rule"] + (" · 已静默" if item["muted"] else " · 追踪中")
            else:
                detail = f"{STATES[item['status']]}   /   " + duration(
                    item["week" if action == "本周" else "seconds"]
                )
                if item["local"]:
                    detail += f"   /   {item['plays']} 次   /   {_date(item['last'])}"
                    if not item["present"]:
                        detail += " · 本地已移除"
            key = item["ref"] if not item["ref"].startswith("l") else "本地"
            groups.append(
                {
                    **row(key, f"{item['title'][:48]}\n       {detail}"),
                    "detail": detail,
                    "status": item.get("status", ""),
                    "tag": key,
                    "work_title": item["title"],
                    "ref": item["ref"],
                }
            )
        pages = max(1, (len(items) + 7) // 8)
        if page > pages:
            raise Tips(f"只有 {pages} 页记录。")
        notes = [
            f"第 {page} / {pages} 页"
            + (f" · 工房 {action} {value} {page + 1}" if page < pages else "")
        ]
        if not groups:
            notes.insert(
                0,
                "本周还没有新增时长。初次同步只建立累计基线，游玩结束后再来看看。"
                if action == "本周"
                else "暂时没有相符记录。用「工房 想玩 v4」加入作品，或在 Playnite 中同步。",
            )
        data = panel(groups=[group("", groups)], title=name, subtitle=subtitle, notes=notes)
        data.update(
            private=True,
            shelf_page=f"{page:02d} / {pages:02d}",
            action_line="引用此图回复「看 1」「玩过 1」或「跟随 1」",
        )
        if action == "本周":
            data["week"] = view["week"]
        return await self.picture(data, layout=Layout.PANEL)

    async def _title(self, value: str):
        if len(value) > 120:
            raise Tips("作品名称太长，请换一个较短的关键词。")
        if DIRECT.fullmatch(value):
            return await self._work("看", value)
        items = []
        if self.settings.bangumi.enabled:
            try:
                items = await self.runtime.bangumi.search(value, limit=3)
                if items:
                    items = await self.runtime.bangumi.details(items[:3]) or items[:3]
            except Tips:
                pass
        if items:
            cards = await self.bangumi_cards(
                items[:3], badges=[f"Bangumi · b{item.id}" for item in items[:3]]
            )
            for item, c in zip(items, cards, strict=False):
                company = " / ".join(item.info("开发", "开发商", "制作")[:2])
                c["desc"] = [
                    x
                    for x in [
                        item.date or "日期待定",
                        company,
                        item.name if item.name != item.display_title else "",
                    ]
                    if x
                ]
        else:
            rows = (await self.runtime.vndb.request_by_vn(value))[:3]
            if not rows:
                raise Tips("没有相符作品，请换一个关键词。")
            cards = await self.vn_cards(rows, badges=[item.id for item in rows])
            for item, c in zip(rows, cards, strict=True):
                company = " / ".join((x.original or x.name) for x in (item.developers or [])[:2])
                c["desc"] = [x for x in [item.released or "日期待定", company] if x]
        data = gallery(cards=cards, title="找到了这些作品", subtitle=value)
        data["action_line"] = "引用回复「看 1」「想玩 1」或「版本 1」"
        return await self.picture(data, layout=Layout.GALLERY)

    async def _suggest(self, action, value, pick=None):
        if action == "找" and is_title(value):
            return await self._title(value)
        binding = self.runtime.library.binding
        exclude = set()
        if binding.allowed(owner_of(self.event), self.target):
            exclude = await self.runtime.library.exclude(self.owner)
        recent = [
            r
            for r in self.runtime.choices.records
            if r.target == self.target
            and r.user == str(self.event.get_sender_id())
            and r.sheet.query
            and time.monotonic() - r.at < 1200
        ]
        if action in ("换一批", "更短"):
            replied = self.runtime.choices.lookup(self.event, require_quote=True)
            last = replied if replied and replied.sheet.query else recent[-1] if recent else None
            if not last:
                raise Tips("还没有可继续的推荐。试试「工房 找 简中 校园 8小时内 -恐怖」。")
            value = last.sheet.query.strip()
        if not value:
            value = "简中"
        if pick:
            value = f"@{pick.ref} {value}"
        seed = re.match(r"^@(v[1-9]\d*)\s+", value)
        raw = value[seed.end() :] if seed else value
        if action == "更短":
            original = await self.runtime.discovery.parse(raw)
            minutes = original.minutes or 720
            if minutes <= 30:
                raise Tips("当前已经限定在半小时内。")
            raw = " ".join(
                t
                for t in raw.split()
                if not re.fullmatch(r"(?:[\d.]+(?:小时|时|h)(?:以内|内|以下)?|短篇|短作)", t, re.I)
            )
            raw += f" {max(0.5, minutes / 120):.1f}小时内"
            value = (seed[0] if seed else "") + raw.strip()
        if seed:
            exclude.add(seed[1])
            query = await self.runtime.discovery.similar(seed[1], raw)
        else:
            query = await self.runtime.discovery.parse(raw)
        shown = {p.ref for batch in recent[-5:] for p in batch.sheet.picks}
        candidates, unknown = await self.runtime.discovery.select(query, exclude | shown)
        if not candidates and recent:
            candidates, unknown = await self.runtime.discovery.select(
                query, exclude | shown, page=2
            )
        if not candidates:
            raise Tips(f"未找到满足「{query.label}」的新候选。可放宽时长或删去一个标签。")
        images = await self.vndb_covers([c.vn for c in candidates])
        cards = []
        for candidate, image in zip(candidates, images, strict=True):
            vn = candidate.vn
            title = next(
                (t.title for t in vn.titles or [] if t.lang == "zh-Hans" and t.official),
                vn.display_title,
            )
            cards.append(
                card(image=image, ref=vn.id, subtitle=title, badge=vn.id, desc=candidate.reasons)
            )
        data = gallery(cards=cards, title="今晚，读哪一部？", subtitle=query.label)
        data["query"] = value
        data["action_line"] = "引用回复「想玩 1」「类似 2」「更短」「换一批」"
        data["subtitle"] += " · 仅依社区现有资料"
        if exclude - ({seed[1]} if seed else set()):
            data["subtitle"] += " · 已排除个人游玩记录"
        if query.minutes and unknown:
            data["subtitle"] += f" · {unknown} 部时长未明未入选"
        await self.runtime.db.count("recommend", len(candidates))
        await self.runtime.db.count("repeat", len(shown & {c.vn.id for c in candidates}))
        return await self.picture(data, layout=Layout.GALLERY)

    async def _work(self, action, args):
        key, _, tail = args.partition(" ")
        if action in WATCH | {"版本"} and key in {
            "简中",
            "官中",
            "繁中",
            "补丁",
            "中文",
            "非机翻",
            "Windows",
            "Switch",
        }:
            key, tail = "", args
        pick, delivery = self.runtime.choices.resolve(self.event, key)
        if tail and action not in WATCH | {"版本", "类似"}:
            raise Tips("一次只能选择一部作品。")
        if (
            delivery
            and not delivery.used
            and action in {"看", "想玩"}
            and time.monotonic() - delivery.at <= 600
        ):
            await self.runtime.db.count("opened" if action == "看" else "wished")
            delivery.used = True
        if action in STATUS or action == "收藏":
            owner = self.owner
            if pick.title == pick.ref:
                pick = await self._metadata(pick)
            if action == "收藏":
                ok = await self.runtime.collection.add(
                    owner, CollectionEntry(id=pick.ref, title=pick.title, kind="vn")
                )
                return self.text(f"已收藏「{pick.title}」。" if ok else "已经收藏，或收藏夹已满。")
            await self.runtime.library.set_status(owner, pick.ref, pick.title, STATUS[action])
            return self.text(
                f"「{pick.title}」已"
                + ("取消手动标记，恢复跟随本地记录。" if action == "跟随" else f"标记为{action}。")
                + "\n工房 游戏库 · 查看个人记录"
            )
        if action == "看":
            if pick.ref.startswith("l"):
                entry = next(
                    (
                        x
                        for x in (await self.runtime.library.read(self.owner))["entries"]
                        if x["ref"] == pick.ref
                    ),
                    None,
                )
                if not entry:
                    raise Tips("本地记录已变化，请重新打开游戏库。")
                return self.text(
                    f"{entry['title']}\n{duration(entry['seconds'])} · {entry['plays']} 次\n最近游玩 {_date(entry['last'])}\n在 Playnite 中右键关联作品编号，即可查看在线资料。"
                )
            cmd = (
                BangumiCommand(self.runtime, self.event)
                if pick.ref.startswith("b")
                else VndbIdCommand(self.runtime, self.event)
            )
            value = pick.ref[1:] if pick.ref.startswith("b") else pick.ref
            async for result in cmd.execute(value):
                self.sheet = cmd.sheet
                return result
            raise Tips("没有找到这部作品。")
        if action in WATCH - {"关注"}:
            if pick.ref.startswith("b"):
                pick = await self._metadata(pick, need_vn=True)
            n = await self.runtime.releases.change(
                self.owner, self.target, pick.ref, action, Rule.parse(tail).label if tail else ""
            )
            return self.text(f"{action} · 更新了 {n} 条版本提醒。")
        pick = await self._metadata(pick, need_vn=True)
        if action == "类似":
            return await self._suggest(action, tail, pick)
        rule = Rule.parse(tail)
        if action == "关注":
            await self.runtime.releases.follow(self.owner, self.target, pick.ref, pick.title, rule)
            return self.text(
                f"已关注「{pick.title}」的{rule.label}版本。新增记录或日期变化时会在当前会话提醒。\n工房 取消关注 {pick.ref}"
            )
        rows = await self.runtime.releases.select(pick.ref, rule)
        rows.sort(
            key=lambda r: (r["kind"] == "complete", r["official"] is True, r["released"]),
            reverse=True,
        )
        content = [row(r["id"], describe(r) + "\n" + stamp_label(r["released"])) for r in rows[:12]]
        if not rows:
            content = [row("暂无记录", "未找到符合条件的发行资料。可换一个平台或取消语言限定。")]
        data = panel(
            groups=[group(rule.label, content)],
            title="发行版本",
            subtitle=pick.title,
            notes=[
                f"共 {len(rows)} 条，最多展示 12 条。资料来自 VNDB，购买和补丁可用性请以发行方为准。"
            ],
        )
        data.update(ref=pick.ref, action_line="引用回复「关注 官中」追踪新增与改期")
        # A private local title is not a public renderer input.
        if delivery and delivery.sheet.private:
            data["private"] = True
        return await self.picture(data, layout=Layout.PANEL)

    async def execute(self, value):
        action, _, args = value.strip().partition(" ")
        args = args.strip()
        if action not in ACTIONS | {"收藏", "推荐"}:
            raise Tips("请发送「工房 帮助」查看指令。")
        if action in DISCOVER | {"看", "版本", "关注", "推荐"}:
            self.runtime.cooldown.check(f"{self.target}::{self.event.get_sender_id()}::{action}")
        try:
            if action in LIBRARY:
                yield await self._library(action, args)
            elif action in (DISCOVER - {"类似"}) | {"推荐"}:
                yield await asyncio.wait_for(self._suggest(action, args), 65)
            else:
                yield await self._work(action, args)
        except TimeoutError as error:
            raise Tips("资料查询超时，请稍后再试。") from error
