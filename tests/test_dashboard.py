"""Management API and QQ image operations, without a live bot or Playnite database."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image
from test_daily import ROOT, Theme, Tips, module
from test_delivery import event
from test_library import game, payload
from test_regressions import MemoryKV

AtelierRuntime = module("runtime").AtelierRuntime
Dashboard = module("webui").Dashboard
Publisher = module("dispatch").Publisher
Action = module("command.actions").ActionCommand
play = module("service.playnite")
out = module("service.output")
is_title = module("service.discovery").is_title
Rule = module("service.releases").Rule
Settings = module("settings").Settings


class Config(dict):
    def save_config(self):
        pass


class TestDashboard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Config(
            librarySetting={"adapter": "channel", "group": "1234", "account": "60001"},
            renderSetting={},
        )
        store = MemoryKV()
        self.ctx = store.context = SimpleNamespace(
            get_all_providers=lambda: [
                SimpleNamespace(meta=lambda i=i: SimpleNamespace(id=i))
                for i in ("primary", "spare")
            ],
            llm_generate=AsyncMock(
                return_value=SimpleNamespace(completion_text='["夏末，在海边的车站重逢。"]')
            ),
            registered_web_apis=[],
        )
        self.ctx.register_web_api = lambda *args: self.ctx.registered_web_apis.append(args)
        self.rt = AtelierRuntime(self.cfg, store, Path(tmp.name), ROOT / "resources")
        self.rt.publisher = Publisher(self.rt, self.ctx)
        self.dash = Dashboard(self.rt, self.ctx)
        self.call = self.dash.action
        self.owner = self.rt.library.binding.owner

    async def test_lifecycle_and_safe_overview(self):
        self.dash.register()
        self.assertEqual(len(self.ctx.registered_web_apis), 2)
        view = await self.dash.overview()
        self.assertEqual(len(view["themes"]), 7)
        self.assertEqual(view["device"]["configured"], True)
        self.assertFalse(view["device"]["listening"])
        self.assertNotIn("60001", json.dumps(view, ensure_ascii=False))
        self.dash.close()
        self.assertEqual(self.ctx.registered_web_apis, [])
        with self.assertRaises(ValueError):
            await self.call({"op": "pair", "confirm": True})
        self.rt.bridge.runner = True
        with self.assertRaises(ValueError):
            await self.call({"op": "pair"})
        token = (await self.call({"op": "pair", "label": "PC", "confirm": True}))["token"]
        self.assertNotIn(token, json.dumps(await self.dash.overview()))
        await self.call({"op": "revoke", "confirm": True})
        with self.assertRaises(PermissionError):
            await self.rt.bridge.ingest(play._digest(token), payload())

    async def test_dashboard_links_status_and_playnite(self):
        bridge = self.rt.bridge
        token = play._digest(await bridge.issue("desktop"))
        entry = game(vndb="", bgm="")
        await bridge.ingest(token, payload(1, [entry]))
        await self.call({"op": "link", "local": entry["id"], "ref": "v4"})
        await self.call(
            {"op": "status", "ref": "v4", "title": "Summer", "status": "done", "owner": "unrelated"}
        )
        synced = await bridge.ingest(token, payload(2, [entry]))
        self.assertEqual(synced["shelf"][0]["local"], [entry["id"]])
        self.assertEqual(synced["shelf"][0]["status"], "done")
        self.assertFalse((await self.rt.library.read("unrelated"))["entries"])
        await self.call({"op": "status", "ref": "v4", "status": "auto"})
        await self.call({"op": "link", "local": entry["id"], "auto": True})
        view = await self.dash.overview()
        self.assertEqual(view["library"]["entries"][0]["ref"], entry["id"])
        self.assertNotIn("aliases", view["library"])

    async def test_public_link_lookup_never_uses_titles_or_play_counters(self):
        bridge = self.rt.bridge
        token = play._digest(await bridge.issue("pc"))
        row = game(vndb="", completion="")
        await bridge.ingest(token, payload(1, [row]))
        library = self.rt.library
        view = await library.read(self.owner)
        self.assertEqual(view["entries"][0]["status"], "recorded")
        await library.set_status(self.owner, "b13", row["title"], "paused")
        self.rt.catalog.delay = 0
        self.rt.catalog.launch()
        self.assertFalse(self.rt.catalog.running)
        with self.assertRaises(ValueError):
            await self.call({"op": "catalog"})
        self.rt.bangumi.subject = AsyncMock(
            return_value=SimpleNamespace(id=13, type=4, vndb_id="v4")
        )
        await self.call({"op": "catalog", "confirm": True})
        await self.rt.catalog.task
        self.assertEqual((await self.call({"op": "catalogStatus"}))["linked"], 1)
        view = await library.read(self.owner)
        entry = view["entries"][0]
        self.assertEqual(
            (entry["ref"], entry["bgm"], entry["seconds"], entry["status"]),
            ("v4", "b13", 600, "paused"),
        )
        self.assertEqual(await library.exclude(self.owner), {"v4"})
        self.assertEqual(
            (await bridge.ingest(token, payload(2, [row])))["links"], {row["id"]: "v4 b13"}
        )
        await self.rt.catalog.refresh()
        self.rt.bangumi.subject.assert_awaited_once_with(13)
        await library.link(self.owner, row["id"], "v99")
        self.assertEqual((await library.read(self.owner))["entries"][0]["ref"], "v99")
        await library.link(self.owner, row["id"], None)
        self.assertEqual((await library.read(self.owner))["entries"][0]["ref"], "v4")
        other = game(vndb="v4", bgm="b23", id="l" + "b" * 32)
        await bridge.ingest(token, payload(3, [row, other]))
        self.assertEqual(
            {r["ref"] for r in (await library.read(self.owner))["entries"]}, {"b13", "v4"}
        )
        self.assertFalse((await library.read("different-owner"))["entries"])

    async def test_conflicting_catalog_links_and_shutdown(self):
        subject = module("types.bangumi").BangumiSubject

        def links(*ids):
            return subject(
                id=13,
                type=4,
                infobox=[{"key": "VNDB", "value": "https://vndb.org/" + v} for v in ids],
            )

        self.assertEqual(links("v4", "v5").vndb_id, "")
        self.assertEqual(links("v4", "v4").vndb_id, "v4")
        self.assertEqual(links("v4/other", "p123").vndb_id, "")
        bridge = self.rt.bridge
        token = play._digest(await bridge.issue("pc"))
        rows = [game(vndb="", bgm=f"b{n}", id="l" + str(n) * 32) for n in [1, 2, 3, 4]]
        await bridge.ingest(token, payload(1, rows))
        self.rt.catalog.delay = 0
        self.rt.bangumi.subject = AsyncMock(side_effect=TimeoutError())
        self.rt.settings.library.resolve_catalog = True
        self.rt.catalog.launch()
        await self.rt.catalog.task
        self.assertEqual(self.rt.catalog.stats["errors"], 3)
        self.assertEqual(len((await self.rt.library.read(self.owner))["entries"]), 4)
        self.rt.catalog.launch()
        await self.rt.catalog.terminate()
        self.assertFalse(self.rt.catalog.running)

    async def test_themes_and_providers_survive_reload(self):
        for theme in Theme:
            await self.call({"op": "theme", "theme": theme.value})
            self.assertEqual(Settings.from_config(self.cfg).render.theme, theme)
            self.assertTrue(
                (ROOT / "pages" / "atelier" / "assets" / f"{theme.value}.webp").is_file()
            )
        providers = ["spare", "primary", "spare"]
        await self.call(
            {
                "op": "translation",
                "enabled": True,
                "providers": providers,
                "timeout": 5,
                "ttlDays": 1,
            }
        )
        self.assertEqual(Settings.from_config(self.cfg).translation.providers, ("spare", "primary"))
        check = await self.call({"op": "test", "providers": providers, "timeout": 7})
        self.assertEqual(check["provider"], "spare")
        self.assertEqual(self.ctx.llm_generate.await_args.kwargs["contexts"], [])
        for data in (
            {"op": "translation", "enabled": True, "providers": []},
            {"op": "test", "providers": ["missing"]},
            {"op": "theme", "theme": "unknown"},
            {"op": "test", "timeout": False},
            {"op": "art", "ids": ["not-a-ref"]},
        ):
            with self.assertRaises(ValueError):
                await self.call(data)

    async def test_switches_rules_and_retry_constraints(self):
        target = self.rt.library.binding.target
        await self.rt.subscription.add(target)
        data = {
            "op": "policy",
            "target": target,
            "policy": {
                "time": "06:25",
                "count": 7,
                "columns": ["new"],
                "theme": "cinema",
                "short": True,
            },
        }
        await self.call(data)
        self.assertEqual((await self.rt.publisher.policies())[target].sections, ("digest",))
        with self.assertRaises(ValueError):
            await self.call({"op": "retry", "target": target, "section": "digest"})
        await self.call({**data, "policy": None})
        self.assertEqual(await self.rt.publisher.policies(), {})
        await self.call({"op": "unsubscribe", "target": target})
        with self.assertRaises(ValueError):
            await self.call(data)
        self.rt.releases.select = AsyncMock(return_value=[])
        record = {
            "op": "watch",
            "action": "关注",
            "title": "Summer",
            "ref": "v4",
            "rule": "官中 Windows",
        }
        await self.call(record)
        await self.call({**record, "action": "静默"})
        self.assertTrue((await self.dash.overview())["watches"][0]["muted"])
        await self.call({**record, "action": "取消关注"})
        self.assertFalse((await self.dash.overview())["watches"])

    async def test_private_library_images_are_local_even_on_first_week(self):
        obj = Action(self.rt, event("60001"))
        with patch.object(
            self.rt.renderer, "render", AsyncMock(side_effect=AssertionError)
        ) as remote:
            result = await obj._library("本周", "")
            self.assertEqual(len(result.chain), 1)
            self.assertIsNone(obj.sheet)
            for i in range(10):
                await self.rt.library.set_status(self.owner, f"v{i + 1}", "夏日" * 60, "wish")
            await obj._library("游戏库", "2")
            self.assertEqual(len(obj.sheet.picks), 2)
            self.assertTrue(obj.sheet.private)
            remote.assert_not_awaited()
            with self.assertRaises(Tips):
                await Action(self.rt, event("60001", "channel:FriendMessage:60001"))._library(
                    "游戏库", ""
                )
        img = out._shelf(
            {
                "groups": [],
                "title": "本周",
                "subtitle": "起始记录",
                "week": [0] * 7,
                "notes": ["暂时没有记录"],
                "shelf_page": "01 / 01",
            }
        )
        self.assertEqual(Image.open(io.BytesIO(img)).width, 1000)

    def test_titles_and_rules(self):
        self.assertTrue(is_title("CLANNAD"))
        self.assertTrue(is_title("White Album 2"))
        for q in ("简中 校园 8小时内 -恐怖", "短篇", "Switch", "-未知", "g48", ""):
            self.assertFalse(is_title(q))
        self.assertEqual(Rule.parse(Rule.parse("psv 简中 补丁").label).platform, "psv")
