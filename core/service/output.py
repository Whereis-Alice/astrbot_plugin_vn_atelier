"""QQ image transport and offline typography for private records and fallback messages."""

from __future__ import annotations

import asyncio
import io
import re
from pathlib import Path

from astrbot.api import logger
from astrbot.api import message_components as comp
from astrbot.api.event import MessageChain
from PIL import Image, ImageDraw, ImageFont

QQ = frozenset({"aiocqhttp", "onebot", "qq_official", "qqofficial", "qq"})
FONT_DIR = Path("/usr/share/fonts/opentype/noto")


def _font(px: int, bold: bool = False):
    name = "Bold" if bold else "Regular"
    candidates = [
        (FONT_DIR / f"NotoSansCJK-{name}.ttc", 2),
        (FONT_DIR / f"NotoSerifCJK-{name}.ttc", 2),
        (Path("C:/Windows/Fonts") / ("msyhbd.ttc" if bold else "msyh.ttc"), 0),
        (Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"), 0),
        (Path("/System/Library/Fonts/PingFang.ttc"), 0),
        (Path("simhei.ttf"), 0),
    ]
    for path, index in candidates:
        try:
            return ImageFont.truetype(str(path), px, index=index)
        except OSError:
            continue
    return ImageFont.load_default(size=px)


def _lines(draw, text, font, max_width, limit=46):
    result = []
    for line in text.strip().splitlines():
        buf = ""
        for char in line:
            if draw.textlength(buf + char, font=font) > max_width:
                result.append(buf)
                buf = ""
            buf += char
            if len(result) >= limit:
                return [*result, "… 余下内容请分批查看"]
        result.append(buf)
        if len(result) >= limit:
            break
    return result


def _paint(
    text: str, title: str, qr: bool, week: list | None, index: list[str] | None = None
) -> bytes:
    """Private text never goes to a remote HTML renderer or translation provider."""
    width = 1000
    body, heading, tiny = _font(29), _font(40, True), _font(21)
    copy = text[:4800].strip() or "暂无记录"
    dummy = ImageDraw.Draw(Image.new("RGB", (2, 2)))
    lines = index[:128] if index else _lines(dummy, copy, body, 864)
    urls = re.findall(r"https?://[^\s<>「」】]+", copy)[:3] if qr else []
    graph = 170 if week else 0
    step = 60 if index else 48
    height = 235 + len(lines) * step + (252 if urls else 0) + graph
    canvas = Image.new("RGB", (width, height), "#fbf6ef")
    draw = ImageDraw.Draw(canvas)
    for y in range(138):
        a = y / 138
        draw.line(
            (0, y, width, y), fill=(round(34 + 48 * a), round(46 + 23 * a), round(83 + 30 * a))
        )
    for x, y, r in [
        (876, 42, 3),
        (921, 84, 6),
        (722, 77, 2),
        (792, 33, 5),
        (835, 108, 2),
        (686, 41, 3),
        (954, 31, 2),
    ]:
        draw.polygon([(x - r, y), (x, y - r * 2), (x + r, y), (x, y + r * 2)], fill="#ffdbab")
    draw.ellipse((823, 29, 887, 93), fill="#ffd6ac")
    draw.ellipse((811, 21, 875, 85), fill="#40406a")
    draw.text(
        (58, 15),
        "G A L    A T E L I E R     /     私 人 书 简"
        if week
        else "G A L    A T E L I E R    /    工 房 来 信",
        font=tiny,
        fill="#f0c9ad",
    )
    draw.text((57, 56), _fit(draw, title, heading, 712), font=heading, fill="#fff9ef")
    if week:
        peak = max(max(week), 1)
        for i, value in enumerate(week[:7]):
            x = 79 + i * 124
            h = max(5, round(value / peak * 80))
            draw.rounded_rectangle(
                (x, 257 - h, x + 83, 257),
                radius=min(h // 2, 12),
                fill="#bb6872" if value else "#e7ded8",
            )
            draw.text((x + 41, 282), "一二三四五六日"[i], font=tiny, anchor="mm", fill="#766c7f")
            if value:
                draw.text(
                    (x + 41, 239 - h),
                    f"{value / 3600:.1f}h",
                    font=tiny,
                    anchor="mm",
                    fill="#9f5260",
                )
    for i, line in enumerate(lines):
        y = 164 + i * step + graph
        if index:
            match = re.match(r"^(\d{2,3}|·)  (.*)", line)
            if match:
                number, label = match.groups()
                label, _, detail = label.partition("   /   ")
                draw.rounded_rectangle((45, y - 4, 955, y + 49), radius=12, fill="#fffefd")
                draw.rounded_rectangle((57, y + 2, 117, y + 43), radius=9, fill="#f1e1e8")
                draw.text((87, y + 22), number, font=tiny, fill="#884560", anchor="mm")
                side = _fit(draw, detail, tiny, 267)
                space = 785 - draw.textlength(side, font=tiny)
                draw.text(
                    (138, y + 21),
                    _fit(draw, label, body, space),
                    font=body,
                    fill="#302d4e",
                    anchor="lm",
                )
                draw.text((938, y + 22), side, font=tiny, fill="#785575", anchor="rm")
            else:
                draw.text(
                    (58, y + 20),
                    _fit(draw, line, body, 882),
                    font=body,
                    fill="#68435c" if i < 2 else "#3c385a",
                    anchor="lm",
                )
            continue
        draw.text(
            (58, y),
            line,
            font=body,
            fill="#342e45" if not re.match(r"^\d\d\s", line) else "#98445a",
        )
    if urls:
        try:
            import qrcode

            for i, url in enumerate(urls):
                matrix = qrcode.make(url).convert("RGB")
                canvas.paste(
                    matrix.resize((224, 224), Image.Resampling.NEAREST),
                    (62 + i * 301, height - 287),
                )
        except (ImportError, ValueError, OverflowError):
            logger.debug("[Gal工房] 二维码不可用，保留图片中的链接")
    draw.line((58, height - 57, 942, height - 57), fill="#d8c7ba", width=2)
    y = height - 33
    draw.polygon([(58, y), (67, y - 12), (76, y), (67, y + 12)], fill="#ae7080")
    draw.text((87, height - 47), "工房 帮助", font=tiny, fill="#805465")
    draw.text(
        (940, height - 47), "VISUAL NOVEL   /   LETTER", font=tiny, fill="#805465", anchor="ra"
    )
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", compress_level=3)
    return buffer.getvalue()


async def note(text: str, title: str = "Gal 工房", *, qr=False, week=None):
    return comp.Image.fromBytes(await asyncio.to_thread(_paint, text, title, qr, week))


def _compact_index(data: dict) -> list[str]:
    """Keep numbered choices paired with the same objects when the HTML service is down."""
    groups = [*data.get("sections", []), data]
    if (
        data.get("main_image") is not None
        or sum(len(group.get("cards", [])) for group in groups) < 4
    ):
        return []
    rows = []
    if data.get("ticket"):
        rows.extend([data["action_line"], f"无法引用时发送「工房 看 {data['ticket']}-1」"])
    if data.get("subtitle") and not data.get("sections"):
        rows.append(f"{data.get('number', '')}  {data['subtitle']}".strip())
    for group in groups:
        header = group.get("header") or {}
        if header:
            rows.append("  /  ".join(header.get("text", [])))
        for item in group.get("cards", []):
            number = item.get("number", "·")
            title = item.get("subtitle") or item.get("ref") or "未命名"
            detail = item.get("work_title") if item.get("image_top") else item.get("badge")
            if not detail:
                detail = item.get("ref") or ""
            rows.append(f"{number}  {title}" + (f"   /   {detail}" if detail else ""))
    rows.extend(s for s in data.get("notes", []) if "失败" in s or "暂未能查询" in s)
    return rows


async def fallback_card(renderer, data: dict, title: str = "Gal 工房"):
    index = _compact_index(data)
    if not index:
        return await note(renderer.plain_text(data), title)
    png = await asyncio.to_thread(_paint, "", data.get("title") or title, False, None, index)
    return comp.Image.fromBytes(png)


def is_qq(event):
    return event.get_platform_name() in QQ


async def text_result(event, text: str, *, qr=False):
    if is_qq(event):
        return event.chain_result([await note(text, qr=qr)])
    return event.plain_result(text)


async def prompt(event, text):
    await event.send(await text_result(event, text))


async def images_only(event, result):
    """Fold any legacy plain parts into a single local image for QQ."""
    if not is_qq(event) or all(isinstance(c, comp.Image) for c in result.chain):
        return result
    lines = [c.text for c in result.chain if isinstance(c, comp.Plain)]
    return await text_result(event, "\n".join(lines) or "请发送「工房 帮助」查看可用操作。")


async def onebot(bot, group: str, chain: MessageChain) -> str:
    """Use one send operation. Never resubmit an ambiguous network failure."""
    from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
        AiocqhttpMessageEvent,
    )

    payload = await AiocqhttpMessageEvent._parse_onebot_json(chain)
    if len(payload) != 1 or payload[0].get("type") != "image":
        raise ValueError("image required")
    reply = await bot.send_group_msg(group_id=int(group), message=payload)
    return str(reply.get("message_id") or "") if isinstance(reply, dict) else ""


async def deliver_reply(runtime, event, result, sheet):
    result = await images_only(event, result)
    target = str(event.unified_msg_origin)
    user = str(event.get_sender_id())
    if (
        sheet
        and event.get_platform_name() == "aiocqhttp"
        and str(event.get_group_id() or "").isdigit()
        and getattr(event, "bot", None)
    ):
        try:
            mid = await onebot(event.bot, str(event.get_group_id()), result)
        except Exception as error:
            logger.warning("[Gal工房] 群图片发送未确认，避免重复发送（%s）", type(error).__name__)
            return None
        runtime.choices.register(target, user, sheet, mid)
        event.stop_event()
        return None
    if sheet:
        runtime.choices.register(target, user, sheet)
    return result


def _fit(draw, text, font, width):
    s = " ".join(str(text).split())
    if draw.textlength(s, font=font) <= width:
        return s
    lo, hi = 0, len(s)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(s[:mid] + "…", font=font) <= width:
            lo = mid
        else:
            hi = mid - 1
    return s[:lo] + "…"


def _shelf(data) -> bytes:
    """Compose a fixed-size personal page without requesting external images."""
    from PIL import ImageOps

    rows = [r for g in data.get("groups", []) for r in g["rows"]][:8]
    week = data.get("week")
    body_y = 258 + (238 if week else 0)
    height = body_y + max(1, len(rows)) * 135 + 183
    canvas = Image.new("RGB", (1000, height), "#f5f3f8")
    assets = Path(__file__).resolve().parents[2] / "resources" / "theme"
    head = Image.new("RGB", (1000, 247), "#34294f")
    try:
        with Image.open(assets / "platform.webp") as art:
            head = ImageOps.fit(art.convert("RGB"), head.size, centering=(0.65, 0.42))
    except OSError:
        pass
    tint = Image.new("RGBA", head.size)
    shade = ImageDraw.Draw(tint)
    for x in range(head.width):
        shade.line((x, 0, x, head.height), fill=(20, 16, 54, max(5, 153 - x // 5)))
    head.paste(tint, mask=tint)
    canvas.paste(head)
    draw = ImageDraw.Draw(canvas)
    small, body, label, num, heading = (
        _font(22),
        _font(24),
        _font(32, True),
        _font(34, True),
        _font(51, True),
    )
    draw.text(
        (46, 27), "G A L    A T E L I E R       /       私 人 书 简", font=small, fill="#ffdfbc"
    )
    draw.text((44, 73), data["title"], font=heading, fill="#fff6e9")
    draw.text(
        (47, 158),
        _fit(draw, data.get("subtitle", ""), body, 912),
        font=body,
        fill="#fff8ed",
        stroke_width=2,
        stroke_fill="#433454",
    )
    draw.rounded_rectangle((0, 222, 1000, 292), radius=34, fill="#f5f3f8")
    if week:
        draw.rounded_rectangle((32, 246, 968, 466), radius=22, fill="#ffffff")
        peak = max(1, max(week))
        if not any(week):
            draw.text(
                (500, 313), "本周游玩记录将从这里开始", font=label, anchor="mm", fill="#806b9e"
            )
        for i, sec in enumerate(week):
            x = 110 + i * 130
            h = round(105 * sec / peak)
            draw.rounded_rectangle(
                (x - 27, 397 - h, x + 27, 404),
                radius=7,
                fill="#db8467" if sec and sec == peak else "#9073bc" if sec else "#eeeaf5",
            )
            if sec:
                shown = f"{sec / 3600:.1f}h" if sec >= 3600 else f"{max(1, sec // 60)}分"
                draw.text((x, 375 - h), shown, anchor="mm", font=small, fill="#6a5688")
            draw.text((x, 431), "一二三四五六日"[i], anchor="mm", font=small, fill="#746788")
    for i, row in enumerate(rows):
        y = body_y + i * 135
        ink, tint = {
            "playing": ("#2f766b", "#e1f2ed"),
            "wish": ("#a6556e", "#fae8ef"),
            "done": ("#5e598f", "#e9e7f8"),
            "paused": ("#96553f", "#ffecdf"),
        }.get(row["status"], ("#6c5b91", "#f0eaf7"))
        draw.rounded_rectangle((32, y, 968, y + 121), radius=20, fill="#ffffff")
        draw.rounded_rectangle((54, y + 21, 133, y + 100), radius=19, fill=tint)
        draw.text((93, y + 59), row["number"], font=num, anchor="mm", fill=ink)
        draw.text(
            (158, y + 11), _fit(draw, row["work_title"], label, 604), font=label, fill="#322845"
        )
        draw.text((158, y + 65), _fit(draw, row["detail"], body, 785), font=body, fill="#68617c")
        draw.text((940, y + 19), row["tag"], font=small, anchor="ra", fill=ink)
    y = body_y + max(1, len(rows)) * 135
    if not rows:
        lines = _lines(draw, data["notes"][0], body, 841, 3)
        for i, line in enumerate(lines[:3]):
            draw.text((52, body_y + 9 + i * 39), line, font=body, fill="#594b70")
    next_page = data["notes"][-1].partition(" · ")[2]
    page_hint = (
        "下一页  /  " + " ".join(next_page.split())
        if next_page
        else "已到最后一页"
        if rows
        else "暂无记录"
    )
    draw.text((49, y + 4), _fit(draw, page_hint, body, 748), font=body, fill="#695584")
    draw.text((949, y + 5), data["shelf_page"], font=small, anchor="ra", fill="#796b8e")
    draw.rounded_rectangle((32, y + 60, 968, y + 149), radius=21, fill="#3d3459")
    draw.text(
        (55, y + 85),
        data["action_line"] if rows else "工房 游戏库   ·   工房 想玩 v4   ·   工房 帮助",
        font=body,
        fill="#fff6ec",
    )
    if rows:
        draw.text(
            (937, y + 85),
            "工房 看 " + data["ticket"] + "-1",
            font=body,
            fill="#ffd3a6",
            anchor="ra",
        )
    buf = io.BytesIO()
    canvas.save(buf, format="PNG", compress_level=3)
    return buf.getvalue()


async def shelf_card(data):
    return comp.Image.fromBytes(await asyncio.to_thread(_shelf, data))
