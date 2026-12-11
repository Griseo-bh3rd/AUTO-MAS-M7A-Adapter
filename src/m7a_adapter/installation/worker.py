"""在受控线程里执行阻塞的安装/校验操作，取消时等写入收尾。

调用方（安装编排与下载校验）共用这一份逻辑：取消不能放开目录锁，也不能让
后台线程继续改文件。
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


async def run_install_worker(
    operation: Callable[[], T], *, cancel_event: threading.Event | None = None
) -> T:
    """安装和回滚一旦开始，取消也要等写入结束，才能释放目录锁。"""

    # 由本协程持有而不是游离任务：取消时仍等文件写入收尾，再交还取消。
    worker = asyncio.gather(asyncio.to_thread(operation))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        if cancel_event is not None:
            cancel_event.set()
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except (asyncio.CancelledError, Exception):
                if worker.done():
                    break
        if not worker.cancelled():
            worker.exception()
        raise


__all__ = ["run_install_worker"]
