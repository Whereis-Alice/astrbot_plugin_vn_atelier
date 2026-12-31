"""No network or Playnite client required. All records are synthetic."""

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp import ClientSession
from test_daily import Settings, Tips, module
from test_regressions import MemoryKV

lib = module("service.library")
play = module("service.playnite")
sub = module("service.subscription")
Storage = module("service.storage").Storage


def game(seconds=600, **kwargs):
    return {
        "id": "l" + "a" * 32,
        "title": "海的那一边",
        "seconds": seconds,
        "plays": 2,
        "last": int(time.time()),
        "vndb": "v4",
        "bgm": "b13",
        "completion": "playing",
        **kwargs,
    }


def payload(seq=1, games=None):
    return {"protocol": 1, "seq": seq, "games": [game()] if games is None else games}


class PersonalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Storage(Path(self.tmp.name))
        self.binding = lib.Binding("mybot", "987654", "123456")
        self.owner = self.binding.owner
        self.library = lib.Library(self.db, self.binding)
        self.bridge = play.PlayniteBridge(self.library, 0)
        self.secret = await self.bridge.issue("test")
        self.key = play._digest(self.secret)

    async def send(self, seq=1, games=None):
        return await self.bridge.ingest(self.key, payload(seq, games))

    async def test_group_account_and_adapter_boundary(self):
        def owner(who, where):
            return self.binding.check(
                SimpleNamespace(
                    get_sender_id=lambda: who,
                    get_platform_name=lambda: "aiocqhttp",
                    unified_msg_origin=where,
                )
            )

        self.assertEqual(owner("123456", self.binding.target), self.owner)
        someone = owner("222222", self.binding.target)
        await self.send()
        self.assertFalse((await self.library.read(someone))["entries"])
        for target in (
            "mybot:GroupMessage:999999",
            "mybot:FriendMessage:123456",
            "other:GroupMessage:987654",
        ):
            with self.assertRaises(Tips):
                owner("123456", target)
        self.assertFalse(lib.Binding().allowed(self.owner, self.binding.target))

    async def test_baseline_week_and_replay(self):
        first = await self.send()
        self.assertEqual((first["seconds"], first["week"]), (600, 0))
        second = await self.send(2, [game(780)])
        repeat = await self.send(2, [game(780)])
        self.assertEqual(second, repeat)
        self.assertEqual(second["week"], 180)
        with self.assertRaises(play.StaleSnapshot):
            await self.send(1)
        self.assertEqual((await self.send(3, [game(200)]))["seconds"], 200)
        self.assertEqual((await self.send(4, [game(780)]))["week"], 180)
        self.assertEqual((await self.send(5, [game(900)]))["week"], 300)

    async def test_end_to_end_reload_and_rotation(self):
        await self.send()
        await self.library.set_status(self.owner, "b13", "海的那一边", "paused")
        await self.bridge.revoke()
        with self.assertRaises(PermissionError):
            await self.send(2)
        new = play.PlayniteBridge(lib.Library(Storage(Path(self.tmp.name)), self.binding), 0)
        token = await new.issue("second")
        result = await new.ingest(play._digest(token), payload(1, [game(780)]))
        self.assertEqual(result["week"], 180)
        self.assertEqual(result["shelf"][0]["status"], "paused")
        self.assertNotIn(token, json.dumps(await new.status()))

    async def test_removal_restoration_and_unmatched(self):
        other = game(90, id="l" + "b" * 32, vndb="", bgm="")
        await self.send(1, [game(), other])
        self.assertEqual(len((await self.library.read(self.owner))["entries"]), 2)
        await self.library.link(self.owner, other["id"], "v4")
        self.assertEqual((await self.send(2, [game(), other]))["seconds"], 690)
        self.assertEqual(len((await self.library.read(self.owner))["entries"]), 1)
        await self.send(3, [])
        view = await self.library.read(self.owner)
        self.assertFalse(view["entries"][0]["present"])
        self.assertEqual(view["seconds"], 690)
        await self.library.link(self.owner, other["id"], None)
        await self.send(4, [game(), other])
        self.assertEqual((await self.library.read(self.owner))["active"], 2)

    async def test_web_overrides_echo_to_playnite_but_do_not_replace_source(self):
        item = game()
        await self.send()
        await self.library.link(self.owner, item["id"], "v42")
        self.assertEqual((await self.send(2))["links"], {item["id"]: "v42"})
        await self.library.link(self.owner, item["id"], "")
        self.assertEqual((await self.send(3))["links"], {item["id"]: ""})
        await self.library.link(self.owner, item["id"], None)
        self.assertEqual((await self.send(4))["links"], {})
        self.assertEqual((await self.library.read(self.owner))["entries"][0]["ref"], item["vndb"])

    async def test_status_override_then_auto(self):
        await self.library.set_status(self.owner, "v4", "works", "wish")
        self.assertEqual((await self.send())["shelf"][0]["status"], "wish")
        await self.library.set_status(self.owner, "v4", "", "auto")
        view = await self.library.read(self.owner)
        self.assertEqual(view["entries"][0]["status"], "playing")
        self.assertEqual(await self.library.exclude(self.owner), {"v4"})

    async def test_invalid_batch_is_atomic(self):
        await self.send()
        for bad in [
            game(-1),
            game(last=10**17),
            game(path="ignored"),
            game(id="xx"),
            game(title=""),
            game(completion="other"),
        ]:
            with self.assertRaises(ValueError):
                await self.send(2, [game(999), bad])
        self.assertEqual((await self.library.read(self.owner))["seconds"], 600)

    async def test_preserve_legacy_and_concurrent_saves(self):
        kv = MemoryKV()
        key = "collection:aiocqhttp:123456"
        kv.values[key] = [
            {"id": k, "kind": kind, "title": k, "added_at": 123.0}
            for k, kind in (("v4", "vn"), ("p1", "producer"), ("c2", "character"))
        ]
        a, b = sub.Collection(kv, self.db), sub.Collection(kv, Storage(Path(self.tmp.name)))
        await asyncio.gather(a.migrate(self.owner), b.migrate(self.owner))
        view = await self.library.read(self.owner)
        self.assertEqual([r["status"] for r in view["entries"]], ["saved"])
        self.assertEqual({e.added_at for e in await a.list(self.owner)}, {123.0})
        await asyncio.gather(
            *(
                x.add(self.owner, sub.CollectionEntry(id=f"v{i}"))
                for i, x in enumerate([a, b] * 5, 5)
            )
        )
        self.assertEqual(await a.clear(self.owner), 13)
        self.assertEqual(await b.list(self.owner), [])
        self.assertEqual(len(kv.values[key]), 3)

    async def test_http_contract(self):
        from aiohttp.test_utils import TestServer

        app = play.web.Application()
        app.router.add_post(play.ROUTE, self.bridge.handle)
        async with TestServer(app) as server, ClientSession() as client:
            url = server.make_url(play.ROUTE)
            headers = {"Authorization": "Bearer " + self.secret}
            self.assertEqual((await client.post(url, json=payload())).status, 401)
            r = await client.post(url, headers=headers, json=payload())
            self.assertEqual((await r.json())["count"], 1)
            self.assertEqual(r.headers["Cache-Control"], "no-store")
            await self.bridge.revoke()
            self.assertEqual((await client.post(url, headers=headers, json=payload())).status, 401)

    async def test_incomplete_settings_disable_listener(self):
        s = Settings.from_config(
            {"librarySetting": {"adapter": "alice", "account": "123456", "port": 16700}}
        )
        self.assertEqual(s.library.port, 0)
