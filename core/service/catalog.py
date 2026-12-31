"""Optional, rate-limited directory lookup. Only public Bangumi IDs leave this process."""

from __future__ import annotations

import asyncio
import time

from astrbot.api import logger

from .library import Library


class Catalog:
    def __init__(self, library: Library, bangumi, settings):
        self.db = library.db
        self.owner = library.binding.owner
        self.bangumi = bangumi
        self.settings = settings
        self.task = None
        self.stopped = False
        self.delay = 1.0
        self.stats = {"total": 0, "processed": 0, "linked": 0, "errors": 0}

    @property
    def running(self):
        return bool(self.task and not self.task.done())

    def status(self):
        return {
            **self.stats,
            "running": self.running,
            "automatic": self.settings.library.resolve_catalog,
            "enabled": bool(self.owner and self.settings.bangumi.enabled),
        }

    def launch(self, *, manual=False):
        if self.stopped or self.running or not self.owner or not self.settings.bangumi.enabled:
            return
        if not manual and not self.settings.library.resolve_catalog:
            return
        self.task = asyncio.create_task(self.refresh())

    async def terminate(self):
        self.stopped = True
        if self.running:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def refresh(self):
        try:
            now = int(time.time())
            rows = await self.db.query(
                """SELECT DISTINCT g.bgm FROM games g
                   LEFT JOIN catalog_links c ON c.owner=g.owner AND c.bgm=g.bgm
                   WHERE g.owner=? AND g.present=1 AND g.manual IS NULL
                   AND g.vndb='' AND g.bgm!=''
                   AND (c.checked IS NULL OR c.checked < ? - CASE WHEN c.vndb='' THEN 604800 ELSE 2592000 END)
                   ORDER BY c.checked LIMIT 100""",
                self.owner,
                now,
            )
            if not rows:
                return
            self.stats = {"total": len(rows), "processed": 0, "linked": 0, "errors": 0}
            fails = 0
            for i, row in enumerate(rows):
                if i:
                    await asyncio.sleep(self.delay)
                key = row["bgm"]
                try:
                    item = await self.bangumi.subject(int(key[1:]))
                    if item is not None and (item.type != 4 or f"b{item.id}" != key):
                        raise ValueError("Unexpected Bangumi record")
                    vid = item.vndb_id if item else ""
                    await self.db.execute(
                        """INSERT OR REPLACE INTO catalog_links(owner,bgm,vndb,checked)
                           VALUES(?,?,?,?)""",
                        self.owner,
                        key,
                        vid,
                        int(time.time()),
                    )
                    self.stats["linked"] += int(bool(vid))
                    fails = 0
                except Exception as error:
                    self.stats["errors"] += 1
                    fails += 1
                    if fails >= 3:
                        logger.warning(
                            "[Gal工房] 暂停目录核对，稍后可继续（%s）", type(error).__name__
                        )
                        break
                finally:
                    self.stats["processed"] += 1
        except Exception as error:
            logger.warning("[Gal工房] 目录核对未完成（%s）", type(error).__name__)
