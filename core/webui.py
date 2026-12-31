"""Dashboard-only management via AstrBot's authenticated plugin page bridge."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import asdict
from datetime import datetime
from urllib.parse import urlsplit

from astrbot.api import logger

from .dispatch import NAMES, Policy
from .service.library import STATES, ref_id
from .service.releases import Rule, describe, stamp_label
from .settings import TranslationSettings
from .types import THEME_LABELS, CacheGroup, CommandType, Theme, Tips

PLUGIN = "astrbot_plugin_vn_atelier"
COLUMNS = ("anniversary", "birthday", "calendar", "new")


def _web():
    try:
        from astrbot.api import web
    except ImportError:
        import quart as web
    return web


def _response(body):
    web = _web()
    headers = {"Cache-Control": "no-store"}
    if hasattr(web, "json_response"):
        return web.json_response(body, headers=headers)
    return web.Response(
        json.dumps(body, ensure_ascii=False),
        headers=headers,
        content_type="application/json; charset=utf-8",
    )


def _text(obj, key, limit=160):
    v = obj.get(key, "")
    if not isinstance(v, str) or len(v) > limit:
        raise ValueError("字段长度或格式错误")
    return v.strip()


class Dashboard:
    def __init__(self, rt, ctx):
        self.rt = rt
        self.ctx = ctx
        self.handlers = []
        self.writing = asyncio.Lock()
        self.cover_limit = asyncio.Semaphore(3)

    def register(self):
        if not hasattr(self.ctx, "register_web_api"):
            return
        for name, method, fn in (("overview", "GET", self.read), ("action", "POST", self.post)):
            path = f"/{PLUGIN}/{name}"
            self.ctx.register_web_api(path, fn, [method], "Gal 工房 · 个人游戏库与推送管理")
            self.handlers.append(fn)

    def close(self):
        apis = getattr(self.ctx, "registered_web_apis", None)
        if isinstance(apis, list):
            apis[:] = [x for x in apis if x[1] not in self.handlers]
        self.handlers.clear()

    async def _api(self, fn):
        try:
            data = await fn()
            return _response({"status": "ok", "message": "", "data": data})
        except (Tips, ValueError) as error:
            msg = (
                str(error)
                if type(error) is ValueError or type(error) is Tips
                else "查询失败，请检查编号或来源设置"
            )
            return _response({"status": "error", "message": msg[:140], "data": None})
        except Exception as error:
            logger.warning("[Gal工房] 管理请求未完成（%s）", type(error).__name__)
            return _response(
                {"status": "error", "message": "无法完成操作，请稍后重试。", "data": None}
            )

    async def read(self):
        return await self._api(self.overview)

    async def post(self):
        async def respond():
            web = _web()
            if hasattr(web, "json_response"):
                body = await web.request.json(default={})
            else:
                body = await web.request.get_json(silent=True)
            if not isinstance(body, dict):
                raise ValueError("请求格式无效")
            return await self.action(body)

        return await self._api(respond)

    async def overview(self):
        rt = self.rt
        binding = rt.library.binding
        owner = binding.owner
        if owner:
            await rt.collection.migrate(owner)
        view = await rt.library.read(owner)
        view.pop("aliases", None)
        config = rt.settings
        tr = config.translation
        policies = await rt.publisher.policies()
        default = Policy.default(config)
        subscriptions = await rt.subscription.all()
        whitelist = rt.subscription.whitelist()
        enabled = await rt.subscription.targets()
        targets = [
            {
                "target": t,
                "active": t in enabled,
                "fixed": t in whitelist,
                "override": t in policies,
                "policy": asdict(policies.get(t, default)),
            }
            for t in dict.fromkeys([*enabled, *subscriptions])
        ]
        watches = await rt.db.query(
            "SELECT ref,title,rule,checked,muted FROM watches WHERE owner=? AND target=? ORDER BY title",
            owner,
            binding.target,
        )
        deliveries = await rt.db.query("SELECT * FROM deliveries ORDER BY started DESC LIMIT 80")
        metrics = await rt.db.query(
            "SELECT name,sum(n) as n FROM metrics WHERE day>=date('now','-13 days') GROUP BY name"
        )
        return {
            "library": view,
            "states": STATES,
            "device": await rt.bridge.status(),
            "catalog": rt.catalog.status(),
            "watches": watches,
            "targets": targets,
            "sections": NAMES,
            "defaultPolicy": asdict(default),
            "deliveries": deliveries,
            "metrics": {r["name"]: r["n"] for r in metrics},
            "themes": {k.value: v for k, v in THEME_LABELS.items()},
            "theme": config.render.theme.value,
            "translation": {
                "enabled": tr.enabled,
                "providers": list(tr.providers),
                "choices": rt.translator.providers(),
                "timeout": tr.timeout,
                "ttlDays": tr.ttl,
                "last": rt.translator.last,
            },
            "group": ("•••" + binding.group[-4:]) if owner else "",
            "account": ("•••" + binding.account[-4:]) if owner else "",
            "now": int(time.time()),
            "today": datetime.now().date().isoformat(),
            "filters": config.content_filter.summary,
        }

    async def _art(self, ids):
        if (
            not isinstance(ids, list)
            or len(ids) > 16
            or any(not isinstance(v, str) or not re.fullmatch(r"[vb][1-9]\d{0,9}", v) for v in ids)
        ):
            raise ValueError("封面查询参数有误")
        rt = self.rt
        result = {}
        safe = not rt.settings.safety.enable_nsfw

        async def one(ref, url, source):
            if urlsplit(url).hostname not in {
                "t.vndb.org",
                "lain.bgm.tv",
                "lain.bangumi.tv",
                "lain.chii.in",
            }:
                return
            async with self.cover_limit:
                value = await rt.assets.fetch(source, url, prefix=True)
                if (
                    value
                    and len(value) < 1600000
                    and value != await rt.assets.error_image(prefix=True)
                ):
                    result[ref] = value

        async def vndb(refs):
            if not refs:
                return
            clauses = [["id", "=", v] for v in refs]
            rows = await rt.vndb.request_by_vn(
                "",
                {
                    "filters": ["or", *clauses] if len(clauses) > 1 else clauses[0],
                    "fields": "id,title,image{url,sexual}",
                    "results": len(refs),
                },
            )
            await asyncio.gather(
                *(
                    one(r.id, r.image.url, CacheGroup.VNDB)
                    for r in rows
                    if r.image and (not safe or r.image.sexual == 0)
                )
            )

        async def bgm(ref):
            item = await rt.bangumi.subject(int(ref[1:]))
            if item and item.cover:
                await one(ref, item.cover, CacheGroup.BANGUMI)

        await asyncio.gather(
            vndb([r for r in ids if r.startswith("v")]),
            *(bgm(r) for r in ids if r.startswith("b")),
            return_exceptions=True,
        )
        return result

    async def _search(self, text):
        if not text:
            raise ValueError("请输入作品标题或编号")
        rt = self.rt
        if re.fullmatch(r"b[1-9]\d{0,9}", text):
            item = await rt.bangumi.subject(int(text[1:]))
            return (
                [
                    {
                        "ref": item.vndb_id or text,
                        "title": item.display_title,
                        "release": item.date,
                        "alt": text,
                    }
                ]
                if item
                else []
            )
        if re.fullmatch(r"v[1-9]\d{0,9}", text):
            rows = await rt.vndb.request_by_id(CommandType.VN, text)
        else:
            rows = await rt.vndb.request_by_vn(text)
        return [
            {"ref": r.id, "title": r.display_title, "release": r.released, "alt": r.title}
            for r in rows[:12]
        ]

    async def action(self, payload):
        kind = _text(payload, "op", 32)
        rt = self.rt
        binding = rt.library.binding
        owner = binding.owner
        if kind == "art":
            return await asyncio.wait_for(self._art(payload.get("ids")), 35)
        if kind == "search":
            return await self._search(_text(payload, "query", 100))
        if kind in {"theme", "policy", "retry", "unsubscribe"}:
            if kind == "theme":
                name = _text(payload, "theme", 30)
                if name not in {t.value for t in Theme}:
                    raise ValueError("未知主题")
                if not rt.persist_theme(Theme(name)):
                    raise ValueError("临时切换成功，但宿主未能保存主题。")
                return {}
            target = _text(payload, "target")
            if target not in {*await rt.subscription.targets(), *await rt.subscription.all()}:
                raise ValueError("未找到这个会话")
            if kind == "unsubscribe":
                if target in rt.subscription.whitelist():
                    raise ValueError("请在插件设置中移除白名单项")
                await rt.subscription.remove(target)
            elif kind == "policy":
                data = payload.get("policy")
                await rt.publisher.save(target, Policy.parse(data) if data is not None else None)
            elif kind == "retry":
                column = _text(payload, "section", 24)
                if column not in NAMES:
                    raise ValueError("栏目不存在")
                records = await rt.db.query(
                    """SELECT state,started FROM deliveries WHERE target=? AND day=? AND section=?""",
                    target,
                    datetime.now().date().isoformat(),
                    column,
                )
                if not records or not (
                    records[0]["state"] == "failed"
                    or (
                        records[0]["state"] in {"building", "sending"}
                        and records[0]["started"] < time.time() - 600
                    )
                ):
                    raise ValueError("仅允许补发今天失败或超时的栏目")
                rt.publisher.start(rt.publisher.run(target=target, only=column))
            return {}
        if kind in {"translation", "test"}:
            ids = payload.get("providers", [])
            if (
                not isinstance(ids, list)
                or len(ids) > 12
                or any(not isinstance(v, str) or v not in rt.translator.providers() for v in ids)
            ):
                raise ValueError("请检查供应商设置，可选择最多 12 个聊天模型")
            ids = list(dict.fromkeys(ids))
            timeout = payload.get("timeout", rt.settings.translation.timeout)
            if type(timeout) is not int or not 3 <= timeout <= 40:
                raise ValueError("请输入 3 至 40 秒的超时时间")
            if kind == "test":
                return await rt.translator.check(ids, timeout=timeout)
            ttl = payload.get("ttlDays", 30)
            enable = payload.get("enabled") is True
            if enable and not ids:
                raise ValueError("开启翻译前请选择至少一位供应商")
            if not (
                type(timeout) is int and 3 <= timeout <= 40 and type(ttl) is int and 0 <= ttl <= 180
            ):
                raise ValueError("请检查超时与缓存天数")
            async with self.writing:
                cfg = {"providers": ids, "enabled": enable, "timeout": timeout, "ttlDays": ttl}
                before = rt.config.get("translationSetting")
                rt.config["translationSetting"] = cfg
                try:
                    rt.config.save_config()
                except Exception:
                    rt.config["translationSetting"] = before
                    raise
                rt.settings.translation = rt.translator.settings = TranslationSettings(
                    enable, tuple(ids), timeout, ttl
                )
                rt.translator.cool.clear()
            return {}
        if not owner:
            raise ValueError("请在插件配置中指定 QQ 账号和私人群")
        if kind == "catalog":
            if not rt.settings.bangumi.enabled:
                raise ValueError("请先启用 Bangumi 数据源")
            if payload.get("confirm") is not True:
                raise ValueError("请确认查询公开的 Bangumi 条目编号")
            rt.catalog.launch(manual=True)
            return rt.catalog.status()
        if kind == "catalogStatus":
            return rt.catalog.status()
        if kind in {"pair", "revoke"}:
            if payload.get("confirm") is not True:
                raise ValueError("请确认设备操作")
            if kind == "pair":
                if not rt.bridge.runner:
                    raise ValueError("同步端口未启用，请先在插件配置中指定端口")
                return {"token": await rt.bridge.issue(_text(payload, "label", 40))}
            await rt.bridge.revoke()
            return {}
        if kind == "link":
            target = _text(payload, "ref") if not payload.get("auto") else None
            await rt.library.link(owner, _text(payload, "local"), target)
            return {}
        ref = ref_id(_text(payload, "ref"))
        if kind == "status":
            await rt.library.set_status(
                owner, ref, _text(payload, "title", 240), _text(payload, "status", 20)
            )
            return {}
        if not ref.startswith("v"):
            raise ValueError("请先关联 VNDB 编号")
        rule = Rule.parse(_text(payload, "rule", 60))
        if kind == "releases":
            rows = await rt.releases.select(ref, rule)
            return [
                {"id": r["id"], "title": describe(r), "date": stamp_label(r["released"])}
                for r in rows
            ]
        if kind == "watch":
            action = _text(payload, "action")
            if action == "关注":
                await self.rt.releases.follow(
                    owner, binding.target, ref, _text(payload, "title", 240), rule
                )
            elif action in {"取消关注", "恢复提醒", "静默"}:
                await rt.releases.change(owner, binding.target, ref, action, rule.label)
            else:
                raise ValueError("未知关注操作")
            return {}
        raise ValueError("未知操作")
