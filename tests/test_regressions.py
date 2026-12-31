"""指令、推送上限、匹配与并发写入回归测试。"""

import asyncio
import copy
import importlib
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot.core.star.filter.command import CommandFilter
from astrbot.core.star.star_handler import star_handlers_registry

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
d = importlib.import_module("test_daily")
main = importlib.import_module(d.PKG + ".main")

storage = d.module("service.subscription")
admin = d.module("command.admin")
collect = d.module("command.collection")
base = d.module("command.base")


def parse(name, text):
    method = getattr(main.VnAtelierPlugin, name)
    md = star_handlers_registry.get_handler_by_full_name(method.__module__ + "_" + method.__name__)
    command = next(f for f in md.event_filters if isinstance(f, CommandFilter))
    extra = {}
    event = SimpleNamespace(
        is_at_or_wake_command=True,
        get_message_str=lambda: text,
        set_extra=lambda key, val: extra.update({key: val}),
    )
    if not command.filter(event, {}):
        raise AssertionError(f"未匹配测试指令 {text}")
    (value,) = extra["parsed_params"].values()
    return value


class Routing(unittest.TestCase):
    def test_rank_with_tag(self):
        self.assertEqual(parse("ranking", "工房 排行 2024 galgame"), "2024 galgame")

    def test_multi_tag(self):
        self.assertEqual(parse("recommend", "工房 推荐 治愈 校园"), "治愈 校园")

    def test_english_title(self):
        self.assertEqual(parse("vn", "工房 作品 White Album 2"), "White Album 2")

    def test_multiword_name(self):
        self.assertEqual(parse("producer", "工房 厂商 Fiction Studio"), "Fiction Studio")

    def test_no_args_default_ranking(self):
        self.assertEqual(parse("ranking", "工房 排行"), "")


def pool(exclude=True, limit=12, n=48, b=47, releases=19):
    rt = d.runtime()
    rt.settings.content_filter.exclude_ai = exclude
    sch = rt.settings.schedule
    sch.anniversary_count = sch.birthday_count = sch.new_release_count = limit
    rt.bangumi.match_vn.return_value = d.BangumiMatch()
    works = [
        d.vn(
            f"v{i}",
            title=f"Fiction {i}",
            alttitle=f"星路第{i}章",
            rating=80,
            votecount=130,
            platforms=["win"],
            image={"url": "https://example.invalid/cover.jpg", "sexual": 0},
        )
        for i in range(1, n + 1)
    ]
    people = [
        d.character(
            f"c{i}",
            original=f"角色情报 {i}",
            vns=[
                {
                    "id": f"v{i}",
                    "title": f"Fiction {i}",
                    "alttitle": f"星路第{i}章",
                    "released": "2024-10-19",
                }
            ],
            image={"url": "https://example.invalid/character.jpg", "sexual": 0},
        )
        for i in range(1, b + 1)
    ]
    new = [
        d.vn(f"v{i + 100}", released="2026-10-19", alttitle=f"新作第{i}章")
        for i in range(1, releases + 1)
    ]
    rt.vndb.request_anniversaries.side_effect = lambda date, limit: works[:limit]
    rt.vndb.request_birthdays.side_effect = lambda date, limit, exclude: people[:limit]
    rt.vndb.request_new_releases.side_effect = lambda date, limit: new[:limit]
    return rt


async def calendar(rt):
    return await d.CalendarComposer(rt).calendar_data(d.DATE, "离线样本")


class Digest(unittest.IsolatedAsyncioTestCase):
    async def test_no_filter_baseline(self):
        data = await calendar(pool(False))
        self.assertEqual([len(s["cards"]) for s in data["sections"]], [12, 12])

    async def test_calendar_cap(self):
        data = await calendar(pool())
        self.assertEqual([len(s["cards"]) for s in data["sections"]], [12, 12])

    async def test_release_cap(self):
        data = await d.CalendarComposer(pool()).new_release_data(d.DATE, "离线样本")
        self.assertEqual(len(data["sections"][0]["cards"]), 12)

    async def test_filtered_then_fill_top_two(self):
        rt = pool(False, limit=2, n=6, b=0)
        rt.settings.content_filter.exclude_keywords = ("第1章",)
        data = await calendar(rt)
        titles = [c["subtitle"] for c in data["sections"][0]["cards"]]
        self.assertEqual(titles, ["星路第2章", "星路第3章"])

    async def test_rejected_cover_consistent_across_views(self):
        rt = pool(False)
        rt.settings.safety.enable_nsfw = False
        stub = "https://example.invalid/flagged-placeholder.jpg"
        work = d.vn("v13", image={"url": stub, "sexual": 1})
        self.assertEqual(d.CalendarComposer(rt).vndb_picture(work), "")
        await base.Composer(rt).vn_cards([work])
        self.assertNotIn(stub, [c.args[1] for c in rt.assets.fetch.await_args_list])

    async def test_full_record_supersedes_partial_match(self):
        partial = d.vn("v9", title="Draft", alttitle=None)
        full = d.vn("v9", title="Draft", alttitle=None, aliases=["星の道"])

        async def search(word, **kwargs):
            return [d.subject(123)] if word == "星の道" else []

        sdk = SimpleNamespace(search=search, subject=AsyncMock(return_value=d.subject(123)))
        self.assertEqual((await d.BangumiData(sdk, d.Settings()).match_vn(full)).status, "matched")
        data = d.BangumiData(sdk, d.Settings())
        self.assertEqual((await data.match_vn(partial)).status, "unmatched")
        self.assertEqual((await data.match_vn(full)).status, "matched")

    async def test_later_year_conflict_overrides_title_match(self):
        partial = d.vn("v8", released=None)
        full = d.vn("v8", released="2008-10-19")
        sdk = SimpleNamespace(
            search=AsyncMock(return_value=[d.subject(123)]),
            subject=AsyncMock(return_value=d.subject(123)),
        )
        self.assertIsNone((await d.BangumiData(sdk, d.Settings()).match_vn(full)).subject)
        data = d.BangumiData(sdk, d.Settings())
        self.assertEqual((await data.match_vn(partial)).status, "matched")
        self.assertIsNone((await data.match_vn(full)).subject)

    async def test_missing_flag_in_shared_cover_path(self):
        rt = pool(False)
        rt.settings.safety.enable_nsfw = False
        stub = "https://example.invalid/unknown.jpg"
        item = d.character("c2", image={"url": stub})
        rt.assets = d.module("service.assets").Assets(None, None, ROOT / "resources")
        rt.assets.fetch = AsyncMock(return_value=d.IMAGE)
        rt.assets.batch = AsyncMock(return_value=[d.IMAGE])
        await base.Composer(rt).character_cards([item])
        self.assertNotIn(
            stub,
            str([rt.assets.batch.await_args_list, rt.assets.fetch.await_args_list]),
        )


class MemoryKV:
    def __init__(self):
        self.values = {}

    async def get_kv_data(self, key, default):
        old = copy.deepcopy(self.values.get(key, default))
        await asyncio.sleep(0)
        return old

    async def put_kv_data(self, key, value):
        self.values[key] = copy.deepcopy(value)

    async def delete_kv_data(self, key):
        self.values.pop(key, None)


def fake_event(umo="unit:GroupMessage:42"):
    return SimpleNamespace(
        get_platform_name=lambda: "unit",
        get_sender_id=lambda: "tester",
        unified_msg_origin=umo,
        plain_result=lambda value: value,
    )


class State(unittest.IsolatedAsyncioTestCase):
    async def test_clear_truthful_count(self):
        rt = d.runtime()
        rt.collection = storage.Collection(MemoryKV())
        rt.library = SimpleNamespace(binding=d.module("service.library").Binding())
        cmd = collect.CollectListCommand(rt, fake_event())
        for i in (1, 2):
            await rt.collection.add(cmd.owner, storage.CollectionEntry(id=f"v{i}"))
        result = [x async for x in cmd.execute("清空")]
        self.assertEqual(await rt.collection.list(cmd.owner), [])
        self.assertIn("2", result[0])

    async def test_distinct_concurrent_collections_survive(self):
        c = storage.Collection(MemoryKV())
        ok = await asyncio.gather(
            *[c.add("same", storage.CollectionEntry(id=f"v{i}")) for i in (1, 2)]
        )
        self.assertEqual(ok, [True, True])
        self.assertEqual({entry.id for entry in await c.list("same")}, {"v1", "v2"})

    async def test_two_subscriptions_survive(self):
        s = storage.Subscription(MemoryKV(), d.Settings())
        keys = ["unit:GroupMessage:41", "unit:GroupMessage:42"]
        ok = await asyncio.gather(*[s.add(k) for k in keys])
        self.assertEqual(ok, [True, True])
        self.assertEqual(set(await s.targets()), set(keys))

    async def test_unsubscribe_reports_remaining_whitelist(self):
        rt = d.runtime()
        rt.settings.schedule.push_list = (("unit", "42"),)
        rt.subscription = storage.Subscription(MemoryKV(), rt.settings)
        umo = rt.subscription.whitelist()[0]
        await rt.subscription.add(umo)
        result = [x async for x in admin.PushCommand(rt, fake_event(umo)).execute("关闭")]
        if umo in await rt.subscription.targets():
            self.assertIn("白名单", result[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
