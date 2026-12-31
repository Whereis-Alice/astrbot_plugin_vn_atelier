"""The adapter is a fake. No group, personal data or provider credentials are used."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from astrbot.api import message_components as comp
from astrbot.api.event import MessageEventResult
from test_daily import ROOT, Settings, Tips, module
from test_regressions import main, parse, pool

dispatch = module("dispatch")
Choices = module("service.choices").Choices
Translator = module("service.translation").Translator
Storage = module("service.storage").Storage
output = module("service.output")
TARGET = "channel:GroupMessage:1234"


def event(user="test", target=TARGET, quote=""):
    return SimpleNamespace(
        unified_msg_origin=target,
        get_sender_id=lambda: user,
        get_platform_name=lambda: "aiocqhttp",
        get_messages=lambda: [comp.Reply(id=quote)] if quote else [],
        get_group_id=lambda: "1234",
        bot=SimpleNamespace(send_group_msg=AsyncMock(return_value={"message_id": 111})),
        stop_event=lambda: None,
        chain_result=lambda chain: MessageEventResult(chain=chain),
    )


class TestChoices(unittest.IsolatedAsyncioTestCase):
    def test_scoping(self):
        c = Choices()
        data, sheet = c.prepare(
            {"cards": [{"ref": "v4", "subtitle": "test"}, {"ref": "b42", "subtitle": "second"}]}
        )
        c.register(TARGET, "test", sheet, "100")
        self.assertEqual(data["cards"][1]["number"], "02")
        self.assertEqual(c.resolve(event(), "2")[0].ref, "b42")
        for ev in [event(user="other"), event(target="elsewhere"), event(quote="99")]:
            with self.assertRaises(Tips):
                c.resolve(ev, "1")
        self.assertEqual(c.resolve(event(quote="100"), "1")[0].ref, "v4")
        c.records[-1].at -= 1201
        with self.assertRaises(Tips):
            c.resolve(event(), sheet.code + "-2")

    def test_multiple_public_cards_require_exact_selection(self):
        c = Choices()
        a, b = [c.prepare({"cards": [{"ref": ref}]})[1] for ref in ("v4", "v5")]
        c.register(TARGET, "", a, "34")
        c.register(TARGET, "", b, "35")
        with self.assertRaises(Tips):
            c.resolve(event(), "1")
        self.assertEqual(c.resolve(event(), a.code + "-1")[0].ref, "v4")
        self.assertEqual(c.resolve(event(quote="35"), "1")[0].ref, "v5")

    def test_aliased_command_handler(self):
        for name, args in (
            ("找", "简中 校园 8小时内 -恐怖"),
            ("游戏库", ""),
            ("看", "1"),
            ("版本", "v4 官中"),
            ("想玩", "2"),
            ("在玩", "1"),
        ):
            self.assertEqual(parse("follow_up", "工房 " + name + " " + args), args)

    async def test_quoted_action_writes_once_and_sends_confirmation_before_stop(self):
        with tempfile.TemporaryDirectory() as root:
            db = Storage(Path(root))
            library = module("service.library")
            binding = library.Binding("channel", "1234", "77777")
            c = Choices()
            sheet = c.prepare({"cards": [{"ref": "v4", "subtitle": "海边的车站"}]})[1]
            c.register(TARGET, "", sheet, "77")
            plugin = object.__new__(main.VnAtelierPlugin)
            plugin.runtime = SimpleNamespace(db=db, choices=c, library=library.Library(db, binding))
            e = event(user="77777", quote="77")
            order = []
            e.plain_result = lambda text: MessageEventResult().message(text)
            e.stop_event = lambda: order.append("stopped")

            async def sent(result):
                self.assertEqual(len(result.chain), 1)
                self.assertIsInstance(result.chain[0], comp.Image)
                order.append("sent")

            e.send = sent
            e.get_message_str = lambda: "想玩 1"
            await plugin.quoted_choice(e)
            self.assertEqual(order, ["sent", "stopped"])
            view = await plugin.runtime.library.read(binding.owner)
            self.assertEqual([(r["ref"], r["status"]) for r in view["entries"]], [("v4", "wish")])
            e.bot.send_group_msg.assert_not_awaited()
            order.clear()
            e.get_message_str = lambda: "1"
            await plugin.quoted_choice(e)
            e.get_message_str = lambda: "玩过 1"
            e.get_messages = lambda: [comp.Reply(id="no-receipt")]
            await plugin.quoted_choice(e)
            self.assertFalse(order)

    async def test_qq_image_and_receipt(self):
        e = event()
        r = await output.text_result(e, "仅一张图")
        self.assertIsInstance(r.chain[0], comp.Image)
        c = Choices()
        sheet = c.prepare({"cards": [{"ref": "v4"}]})[1]
        result = await output.deliver_reply(SimpleNamespace(choices=c), e, r, sheet)
        self.assertIsNone(result)
        e.bot.send_group_msg.assert_awaited_once()
        self.assertEqual(c.resolve(event(quote="111"), "1")[0].ref, "v4")
        self.assertEqual(e.bot.send_group_msg.await_args.kwargs["message"][0]["type"], "image")


class TestPipeline(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Storage(Path(self.tmp.name))
        self.context = SimpleNamespace(send_message=AsyncMock(return_value=True))
        self.settings = Settings()
        self.settings.schedule.calendar = True
        self.settings.schedule.new_releases = True
        self.rt = SimpleNamespace(
            settings=self.settings,
            resources=ROOT / "resources",
            db=self.db,
            subscription=SimpleNamespace(targets=AsyncMock(return_value=[TARGET])),
            choices=Choices(),
        )
        self.pub = dispatch.Publisher(self.rt, self.context)

    @staticmethod
    def frame(label):
        return dispatch.Frame(comp.Image.fromURL(f"https://example.invalid/{label}.jpg"))

    async def test_scheduled_transport_sends_four_independent_messages(self):
        with patch.object(
            dispatch.Edition, "make", AsyncMock(return_value=self.frame("image"))
        ) as make:
            await asyncio.gather(self.pub.run(), self.pub.run())
            self.assertEqual(make.await_count, 4)
        self.assertEqual(self.context.send_message.await_count, 4)
        for call in self.context.send_message.await_args_list:
            self.assertEqual(call.args[0], TARGET)
            self.assertEqual(len(call.args[1].chain), 1)
        rows = await self.db.query("SELECT * FROM deliveries")
        self.assertTrue(all(r["state"] == "sent" and r["attempted"] - r["ready"] < 5 for r in rows))

    async def test_ready_column_sent_before_slow_build(self):
        ready = asyncio.Event()

        async def generate(column, day):
            if column == "anniversary":
                await asyncio.wait_for(ready.wait(), 3)
            return self.frame(column)

        async def send(target, chain):
            ready.set()
            return True

        self.context.send_message.side_effect = send
        with patch.object(dispatch.Edition, "make", AsyncMock(side_effect=generate)):
            await self.pub.run()
        self.assertEqual(self.context.send_message.await_count, 4)

    async def test_failed_send_does_not_cancel_other_columns_and_retry_is_scoped(self):
        self.context.send_message.side_effect = [RuntimeError("error"), False, True, True, True]
        with patch.object(dispatch.Edition, "make", AsyncMock(return_value=self.frame("image"))):
            await self.pub.run()
            self.assertEqual(self.context.send_message.await_count, 4)
            failed = await self.db.query("SELECT * FROM deliveries WHERE state='failed'")
            self.assertEqual(len(failed), 2)
            for _ in range(2):
                await self.pub.run(target=TARGET, only=failed[0]["section"])
            self.assertEqual(self.context.send_message.await_count, 5)

    async def test_no_targets_logs_skip_without_querying(self):
        self.rt.subscription.targets.return_value = []
        with (
            patch.object(dispatch, "Edition") as factory,
            patch.object(dispatch, "logger") as logger,
        ):
            await self.pub.run()
        factory.assert_not_called()
        self.assertIn("未查询内容", logger.info.call_args[0][0])

    async def test_calendar_failure_can_retry_while_an_empty_day_is_final(self):
        self.rt.vndb = SimpleNamespace(
            request_anniversaries=AsyncMock(side_effect=TimeoutError()),
            request_birthdays=AsyncMock(side_effect=TimeoutError()),
        )
        await self.pub.save(TARGET, dispatch.Policy("07:00", ("calendar",)))
        await self.pub.run()
        row = (await self.db.query("SELECT state FROM deliveries"))[0]
        self.assertEqual(row["state"], "failed")
        self.rt.vndb.request_birthdays.side_effect = None
        self.rt.vndb.request_birthdays.return_value = []
        await self.pub.run(target=TARGET, only="calendar")
        row = (await self.db.query("SELECT state FROM deliveries"))[0]
        self.assertEqual(row["state"], "failed")
        self.rt.vndb.request_anniversaries.side_effect = None
        self.rt.vndb.request_anniversaries.return_value = []
        await self.pub.run(target=TARGET, only="calendar")
        await self.pub.run(target=TARGET, only="calendar")
        row = (await self.db.query("SELECT state,tries FROM deliveries"))[0]
        self.assertEqual((row["state"], row["tries"]), ("empty", 3))
        self.context.send_message.assert_not_awaited()

    async def test_no_featured_match_is_empty_and_does_not_enable_retry(self):
        types = module("types")
        no_results = types.NoResultException(types.CommandType.EVENT_TIMED, "01-01")
        self.rt.vndb = SimpleNamespace(
            request_by_event_vn=AsyncMock(side_effect=no_results),
            request_by_event_cha=AsyncMock(side_effect=no_results),
        )
        await self.pub.save(TARGET, dispatch.Policy("07:00", ("anniversary", "birthday")))
        await self.pub.run()
        rows = await self.db.query("SELECT state FROM deliveries")
        self.assertEqual([r["state"] for r in rows], ["empty", "empty"])
        self.context.send_message.assert_not_awaited()

    async def test_digest_does_not_query_disabled_sections_or_hide_an_outage(self):
        self.rt.vndb = SimpleNamespace(
            request_anniversaries=AsyncMock(return_value=[]),
            request_birthdays=AsyncMock(side_effect=TimeoutError()),
        )
        await self.pub.save(TARGET, dispatch.Policy("07:00", ("birthday",), short=True))
        await self.pub.run()
        self.rt.vndb.request_anniversaries.assert_not_awaited()
        row = (await self.db.query("SELECT state FROM deliveries"))[0]
        self.assertEqual(row["state"], "failed")
        self.context.send_message.assert_not_awaited()

    async def test_full_calendar_falls_back_to_one_image_with_all_reply_numbers(self):
        rt = pool()
        rt.resources, rt.choices = self.rt.resources, self.rt.choices
        rt.settings.translation.enabled = True
        rt.settings.translation.providers = ("one", "two")
        providers = SimpleNamespace(llm_generate=AsyncMock(side_effect=TimeoutError()))
        rt.translator = Translator(providers, rt.settings.translation, self.db)
        edition = dispatch.Edition(rt, dispatch.Policy("07:00", ("calendar",)))
        data = await edition.calendar_data(["2027", "01", "01"], "2027年1月1日")
        self.assertEqual([len(s["cards"]) for s in data["sections"]], [12, 12])
        data["sections"][0]["cards"][0]["subtitle"] = "雪の降る日"
        with (
            patch.object(dispatch.Renderer, "_shoot", AsyncMock(side_effect=TimeoutError())),
            patch.object(output, "_paint", wraps=output._paint) as paint,
        ):
            frame = await edition.render(dispatch.Layout.DOSSIER, data)
        self.assertTrue(frame.fallback)
        self.assertIsInstance(frame.image, comp.Image)
        self.assertEqual(providers.llm_generate.await_count, 2)
        self.assertEqual(len(frame.sheet.picks), 24)
        lines = paint.call_args.args[-1]
        self.assertIn(frame.sheet.code + "-1", lines[1])
        numbered = [line for line in lines if line[:2].isdigit() and line[2] == " "]
        self.assertEqual([s[:2] for s in numbered], [f"{i:02d}" for i in range(1, 25)])
        self.assertIn("雪の降る日", numbered[0])
        await self.pub.send(TARGET, frame)
        self.assertEqual(len(self.context.send_message.await_args.args[1].chain), 1)
        self.assertEqual(self.rt.choices.resolve(event(), "24")[0], frame.sheet.picks[-1])

    async def test_calendar_empty_after_composition_error_is_retryable(self):
        rt = pool()
        rt.resources = self.rt.resources
        edition = dispatch.Edition(rt, dispatch.Policy("07:00", ("calendar",)))
        edition.daily_work_cards = AsyncMock(side_effect=RuntimeError())
        edition.birthday_cards = AsyncMock(side_effect=RuntimeError())
        with self.assertRaises(Tips):
            await edition.make("calendar", "2027-01-01")

    async def test_policy_grouping_and_isolation(self):
        self.rt.subscription.targets.return_value = [TARGET, "a:GroupMessage:2", "b:GroupMessage:3"]
        await self.pub.save(TARGET, dispatch.Policy("08:30", ("calendar",), short=True))
        with patch.object(
            dispatch.Edition, "make", AsyncMock(return_value=self.frame("image"))
        ) as make:
            await self.pub.run(minute="07:00")
            self.assertEqual(make.await_count, 4)
            self.assertEqual(self.context.send_message.await_count, 8)
            await self.pub.run(minute="08:30")
            self.assertEqual(make.await_args.args[0], "digest")
            self.assertEqual(self.context.send_message.await_count, 9)

    async def test_translation_fallback_shape_numbers_cache_and_private_exclusion(self):
        cfg = self.settings.translation
        cfg.enabled = True
        cfg.providers = ("first", "second", "third")
        ctx = SimpleNamespace(
            llm_generate=AsyncMock(
                side_effect=[
                    TimeoutError(),
                    SimpleNamespace(completion_text='["相隔 100 年。"]'),
                    SimpleNamespace(completion_text='["相隔 10 年。"]'),
                ]
            )
        )
        translator = Translator(ctx, cfg, self.db)
        payload = {
            "desc": ["10 年ぶりの再会。", "https://example.invalid/x", "只有中文。", "原名：はな"]
        }
        for _ in range(2):
            result = await translator.apply(payload)
            self.assertEqual(result["desc"][0], "相隔 10 年。")
            self.assertEqual(result["desc"][1:], payload["desc"][1:])
        await translator.apply({"private": True, "desc": ["秘密のゲーム"]})
        self.assertEqual(
            [c.kwargs["chat_provider_id"] for c in ctx.llm_generate.await_args_list],
            list(cfg.providers),
        )
        self.assertNotIn("example.invalid", ctx.llm_generate.await_args.kwargs["prompt"])
        self.assertNotIn("はな", ctx.llm_generate.await_args.kwargs["prompt"])
        self.assertEqual(payload["desc"][0], "10 年ぶりの再会。")

    async def test_translation_failure_preserves_source(self):
        cfg = self.settings.translation
        cfg.enabled = True
        cfg.providers = ("not-ready",)
        translator = Translator(
            SimpleNamespace(llm_generate=AsyncMock(side_effect=RuntimeError())), cfg, self.db
        )
        data = {"subtitle": "風の駅", "ref": "v4"}
        self.assertEqual(await translator.apply(data), data)
