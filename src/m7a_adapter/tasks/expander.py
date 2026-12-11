"""L3 执行器：安装目录校验、安装锁、上游环境检查与停止信号。"""

from __future__ import annotations

import asyncio
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

from auto_mas_core import ScriptSkip, UserExpander
from auto_mas_core.host.core import Config
from auto_mas_core.host.services import script_install
from auto_mas_core.host.utils import get_logger
from auto_mas_core.host.utils_common_fluxdown_cli import FluxdownCancelUnconfirmed

from m7a_adapter.cli import probe
from m7a_adapter.cli.errors import (  # noqa: F401
    M7ACliError,
    M7ANotInstalled,
    M7AUnsupported,
)
from m7a_adapter.config.script import M7AConfig
from m7a_adapter.installation import read_version, recover_pending
from m7a_adapter.installation.paths import require_install
from m7a_adapter.installation.update import install_update

logger = get_logger("三月七调度")

AUTO_UPDATE_TIMEOUT = 3600.0


class M7AExpander(UserExpander[M7AConfig]):
    """一个三月七安装目录串行执行其账号；不接管游戏与切号。"""

    def __init__(self, script, config):
        super().__init__(script, config)
        self._access = ExitStack()
        self._stop_event: asyncio.Event | None = None
        self._root: Path | None = None
        self._auto_update_done = False
        self._pending_logs: list[str] = []
        self.begin_time = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")

    @property
    def stop_event(self) -> asyncio.Event:
        if self._stop_event is None:
            self._stop_event = asyncio.Event()
        return self._stop_event

    def on_stop_requested(self) -> None:
        """用户停止任务时先置标记，运行器据此向上游发停止指令。"""

        self.stop_event.set()

    def build_worker(self, user, config):
        from .worker import M7AWorker

        return M7AWorker(self, user, config)

    async def check(self) -> str | ScriptSkip | None:
        """校验安装形态与上游环境；上游忙记良性跳过，环境未就绪记异常。"""

        try:
            root = require_install(self.script_config.Info.Path)
        except M7AUnsupported as error:
            return str(error)
        except M7ANotInstalled as error:
            return str(error)
        if not self.script_config.Info.InstalledVersion:
            self.script_config.Info.InstalledVersion = read_version(root)
        try:
            # 不能用下拉缓存：上一次运行结束后 30 秒内仍会报告 active_run。
            snapshot = await probe.status_fresh(root)
        except (M7ACliError, OSError) as error:
            return f"无法读取三月七运行状态：{error}"
        blocking = snapshot.blocking_reason()
        if blocking:
            return blocking
        hint = snapshot.elevation_hint()
        if hint:
            self._log(hint)
            await self._flush_logs()
        if snapshot.active_run:
            run_id = snapshot.active_run.get("run_id") or "未知编号"
            return ScriptSkip(f"三月七已有任务在运行（{run_id}）")
        return None

    async def prepare(self) -> None:
        root = require_install(self.script_config.Info.Path)
        self._root = root
        self._access.enter_context(script_install.installation_access(root))
        try:
            await recover_pending(root, send_log=self._log)
        except Exception as error:  # noqa: BLE001 - 安装目录不可确认时宁可拒绝运行
            raise RuntimeError(
                f"三月七上次更新未完成，无法安全运行：{error}"
            ) from error

        await self._auto_update_if_needed(root)
        await self._flush_logs()

        # 更新可能替换了可执行文件，也可能恰好遇到另一个任务开始运行：再查一次。
        snapshot = await probe.status_fresh(root)
        if snapshot.active_run:
            run_id = snapshot.active_run.get("run_id") or "未知编号"
            raise RuntimeError(f"三月七已有任务在运行（{run_id}），本次不执行")
        await self.script_config.commit()

    async def _auto_update_if_needed(self, root: Path) -> None:
        if self._auto_update_done:
            return
        self._auto_update_done = True
        update = self.script_config.Update
        if update.AutoUpdateMode != "BeforeRun":
            return
        try:
            outcome = await asyncio.wait_for(
                install_update(
                    root,
                    source=update.Source,
                    channel=update.Channel,
                    cdk=update.MirrorChyanCDK,
                    proxy=Config.proxy,
                    download_dir=Path.cwd() / "data" / "m7a_update",
                    send_log=self._log,
                    should_abort=self.stop_event.is_set,
                ),
                timeout=AUTO_UPDATE_TIMEOUT,
            )
        except asyncio.CancelledError:
            raise
        except FluxdownCancelUnconfirmed:
            # 后台写入权还没收敛：不能当成「更新失败照常跑」，安装目录状态未知。
            logger.opt(exception=True).warning("三月七自动更新：下载器状态无法确认")
            raise RuntimeError("三月七更新状态无法确认，不能开始任务") from None
        except asyncio.TimeoutError:
            logger.warning("三月七自动更新超时，按现有版本继续")
            return
        except Exception as error:  # noqa: BLE001 - 更新失败不阻止本次运行
            logger.opt(exception=True).warning(f"三月七自动更新失败：{error}")
            return
        if outcome.blocking:
            # 目录可能新旧文件混杂：让本轮任务进异常态，别在半坏的安装上驱动游戏。
            raise RuntimeError(outcome.message or "三月七更新未完成")
        if outcome.updated:
            self._log(outcome.message)
        self.script_config.Info.InstalledVersion = read_version(root)
        await self.script_config.commit()

    def _log(self, message: str) -> None:
        """更新/检查期间的同步日志：先入队，由协程在等待点写进调度台。"""

        logger.info(message)
        self._pending_logs.append(message)

    async def _flush_logs(self) -> None:
        if not self._pending_logs:
            return
        text = "\n".join(self._pending_logs)
        self._pending_logs.clear()
        try:
            await self.script_info.append_log(text + "\n")
        except Exception as error:  # noqa: BLE001 - 日志失败不改变调度结果
            logger.warning(f"三月七流程日志写入失败：{error}")

    async def finish(self) -> None:
        await self._flush_logs()
        if self._root is not None:
            probe.invalidate(self._root)
        self._access.close()
        self._access = ExitStack()


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


__all__ = ["M7AExpander", "now_iso"]
