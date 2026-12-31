"""Optional offline browser regression. Only synthetic records are supplied to the page."""

import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.dispatch import Publisher
from core.runtime import AtelierRuntime
from core.service.playnite import _digest
from core.service.releases import Rule
from core.webui import Dashboard

ROOT = Path(__file__).resolve().parents[1]
base = os.getenv("ATELIER_SCREENSHOTS")
root = ROOT / "pages/atelier"


class Cfg(dict):
    def save_config(self):
        pass


class Store:
    def __init__(self):
        self.data = {}
        self.context = self

    async def get_kv_data(self, key, default):
        return self.data.get(key, default)

    async def put_kv_data(self, key, value):
        self.data[key] = value

    def get_all_providers(self):
        return [
            NS(meta=lambda n=n: NS(id=n))
            for n in ("summer-chat", "moonlight", "test-long-provider-000" + "-almost" * 5)
        ]

    async def llm_generate(self, chat_provider_id, **kw):
        if chat_provider_id == "summer-chat":
            raise TimeoutError()
        return NS(completion_text='["夏末，在海边的车站重逢。"]')


async def main():
    s = Store()
    now = int(time.time())
    with tempfile.TemporaryDirectory() as folder:
        rt = AtelierRuntime(
            Cfg(
                librarySetting={"adapter": "test", "group": "888888", "account": "777777"},
                renderSetting={},
            ),
            s,
            Path(folder),
            ROOT / "resources",
        )
        rt.publisher = Publisher(rt, s)
        rt.bridge.runner = True
        dash = Dashboard(rt, s)
        owner = rt.library.binding.owner
        target = rt.library.binding.target
        await rt.subscription.add(target)
        await rt.publisher.new_subscription(target)
        await rt.db.execute(
            "INSERT INTO deliveries VALUES(?,?,?,?,?,?,?,?,?,?)",
            datetime.now().date().isoformat(),
            target,
            "birthday",
            "sent",
            now - 13,
            now - 2,
            now - 1,
            now,
            "",
            1,
        )
        art = AsyncMock(return_value={})
        dash._art = art
        dash._search = AsyncMock(
            return_value=[{"ref": "v301", "title": "海与星之歌", "release": "08-16", "alt": ""}]
        )
        rt.releases.select = AsyncMock(
            return_value=[
                {
                    "id": "r3",
                    "platforms": ["win"],
                    "official": True,
                    "lang": "zh-Hans",
                    "kind": "complete",
                    "patch": False,
                    "mtl": False,
                    "released": "2024-08-17",
                }
            ]
        )

        async def invoke(endpoint, params=None):
            try:
                result = await (dash.overview() if endpoint == "overview" else dash.action(params))
                return json.loads(json.dumps(result))
            except Exception as e:
                print("API ERROR", endpoint, (params or {}).get("op"), repr(e))
                raise

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                channel=os.environ.get("ATELIER_BROWSER"), headless=True
            )
            page = await browser.new_page(
                offline=True, reduced_motion="reduce", viewport={"width": 1440, "height": 1050}
            )
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("requestfailed", lambda req: errors.append(req.url))
            page.set_default_timeout(6500)
            await page.expose_function("bridgeApi", invoke)
            await page.add_init_script(
                "window.AstrBotPluginPage={ready:async()=>{},apiGet:window.bridgeApi,apiPost:window.bridgeApi}"
            )
            await page.goto((root / "index.html").as_uri())

            async def snap(tag):
                if not base:
                    return
                Path(base).mkdir(exist_ok=True, parents=True)
                await page.evaluate("document.fonts.ready")
                await page.screenshot(path=Path(base) / f"ui-{tag}.png", full_page=True)

            loc = page.locator

            async def wait(q):
                await loc(q).first.wait_for(state="visible")

            async def click(q):
                await loc(q).first.click()

            async def act(x):
                await click("[data-action=" + x + "]")

            async def closed():
                await loc("#sheet").wait_for(state="hidden")

            async def nav(k):
                if await loc("#menu").is_visible():
                    await click("#menu")
                await click("#nav [data-page=" + k + "]")
                await wait("#nav [data-page=" + k + "][aria-current=page]")

            async def refresh():
                await act("refresh")
                await page.wait_for_function('!document.querySelector("#refresh").disabled')

            try:
                await wait(".hero")
                await snap("empty")
                await nav("pc")
                await act("pair")
                await act("confirm")
                await wait("#pairKey")
                token = await loc("#pairKey").input_value()
                assert token.startswith("gpa_")
                await act("close")
                await closed()
                names = [
                    "潮声尽头的来信",
                    "星轨的彼端",
                    "落雪的街道",
                    "青空、夏与风",
                    "未寄出的明信片",
                    "以夜为名",
                    "手写的约定",
                    "风铃在等你",
                    "草莓的季节",
                    "夏末的回声",
                    "夏色余晖",
                    "雨，或晴天",
                    "七月进行曲",
                ]
                games = [
                    {
                        "id": "l" + f"{i:032x}",
                        "title": name,
                        "vndb": f"v{i + 1}" if i not in {2, 12} else "",
                        "bgm": "b13" if i == 12 else "",
                        "seconds": (57 - i * 4) * 1800,
                        "plays": 20 - i,
                        "last": now - 86400 * i,
                        "completion": "playing" if i < 3 else "done",
                    }
                    for i, name in enumerate(names)
                ]
                await rt.bridge.ingest(_digest(token), {"seq": 1, "protocol": 1, "games": games})
                await rt.library.set_status(owner, "v88", "落日与纸飞机", "wish")
                await rt.library.set_status(owner, "v87", "碧空幻灯", "wish")
                await rt.releases.follow(owner, target, "v88", "落日与纸飞机", Rule.parse("官中"))
                await refresh()
                await nav("home")
                await snap("firstweek")
                assert "首次同步" in await loc("main").inner_text()
                monday = datetime.now().date() - timedelta(days=datetime.now().date().weekday())
                for i, h in enumerate(
                    [1.5, 0, 3.9, 2.5, 1.4, 0, 0][: datetime.now().date().weekday() + 1]
                ):
                    await rt.db.execute(
                        "INSERT INTO playdays VALUES(?,?,?,?)",
                        owner,
                        games[0]["id"],
                        (monday + timedelta(days=i)).isoformat(),
                        int(3600 * h),
                    )
                await refresh()
                await snap("home")
                await act("recent")
                await wait("#changeState")
                await snap("details")
                await loc("#changeState").select_option("paused")
                await act("setState")
                await closed()
                await page.wait_for_function('d.library.entries.some(g=>g.status==="paused")')
                await nav("pc")
                rt.bangumi.subject = AsyncMock(return_value=NS(id=13, type=4, vndb_id="v45"))
                await act("catalog")
                await act("confirm")
                await closed()
                await page.wait_for_function('d.library.entries.some(g=>g.ref==="v45")')
                await click(".gameRow[data-game]")
                await act("match")
                await loc("#term").fill("v301")
                await click("#searchForm button")
                await act("choose")
                await act("confirm")
                await closed()
                await page.wait_for_function('d.library.entries.some(g=>g.ref==="v301")')
                await nav("library")
                await click('[data-game="v301"]')
                await act("release")
                await wait("#versions .gameRow")
                await loc("#rule").select_option("简中 补丁")
                await act("follow")
                await closed()
                await page.wait_for_function("d.watches.length===2")
                await nav("bell")
                await act("mute")
                await page.wait_for_function("d.watches[0].muted===1")
                await act("unwatch")
                await act("confirm")
                await page.wait_for_function("d.watches.length===1")
                await nav("mail")
                await act("editPolicy")
                await loc("#deliverAt").fill("06:03")
                await loc("#style").select_option("folio")
                await loc("#exclude").fill("样本\n测试")
                await act("savePolicy")
                await closed()
                await page.wait_for_function('d.targets[0].policy.time==="06:03"')
                await nav("art")
                await click("[data-theme=cinema]")
                await act("setTheme")
                await closed()
                await page.wait_for_function('d.theme==="cinema"')
                await nav("lang")
                await click("#provider1")
                await click("#provider0")
                await act("down")
                await click("#translate")
                await act("testLang")
                await wait("#lastCheck .ok")
                assert "夏末" in await loc("#lastCheck").inner_text()
                await snap("translations")
                await act("saveLang")
                await page.wait_for_function("d.translation.enabled===true")
                assert rt.settings.translation.providers == ("summer-chat", "moonlight")
                await nav("library")
                await loc("#query").fill("潮声")
                assert await loc("#list .game").count() == 1
                for width in (1440, 1080, 900, 768, 412, 360, 320):
                    await page.set_viewport_size({"width": width, "height": 920})
                    for k in ("home", "library", "heart", "pc", "mail", "art", "lang", "bell"):
                        await nav(k)
                        if (width == 1440 and k not in ["home", "lang"]) or (
                            width in (360, 412) and k in ["home", "library", "mail", "lang"]
                        ):
                            await snap(k + str(width))
                        overflow = await page.evaluate(
                            """()=>[document.documentElement.scrollWidth-window.innerWidth,Array.from(document.querySelectorAll('main *,header *')).filter(e=>e.clientWidth>0 && e.scrollWidth>e.clientWidth+2 && getComputedStyle(e).overflowX=='visible' && e.tagName!=='IMG').map(e=>[e.className,e.scrollWidth-e.clientWidth]).slice(0,5)]"""
                        )
                        assert not any(overflow), (width, k, overflow)
                    await nav("home")
                    await act("recent")
                    await wait("#changeState")
                    assert not await page.evaluate(
                        'document.querySelector("#dialogBody").scrollWidth>document.querySelector("#dialogBody").clientWidth+1'
                    )
                    await act("close")
                await nav("pc")
                await act("revoke")
                await act("confirm")
                await page.wait_for_function("!d.device.device")
                assert not errors, errors
                print("PASS: 8 pages x 7 widths; actions, changes, pairing & revocation")
            except Exception:
                print("Browser errors:", errors)
                await snap("failure")
                raise
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
