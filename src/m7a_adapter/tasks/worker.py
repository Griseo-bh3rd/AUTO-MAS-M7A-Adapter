"""L4 单账号执行：按绑定目标运行上游任务或流程，处理重试与结果。"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

from auto_mas_core import AutoProxyWorker, UserEntry
from auto_mas_core.host.utils import get_logger

from m7a_adapter.cli.errors import EXIT_BUSY, is_retryable_exit
from m7a_adapter.cli.runner import RunResult, RunTarget, run_target
from m7a_adapter.config.user import M7AUserConfig
from m7a_adapter.notify import send_result
from m7a_adapter.tasks.expander import M7AExpander, now_iso

logger = get_logger("三月七账号")

BUSY_RETRY_DELAY_SECONDS = 20.0
FLUSH_INTERVAL_SECONDS = 1.0
#: 调度台展示的滚动窗口行数；上游完整日志仍在其安装目录的 logs/ 下。
LOG_WINDOW_LINES = 400


class M7AWorker(AutoProxyWorker):
    """一个账号的一次调度：目标 → 上游进程 → 结果与通知。"""

    def __init__(
        self, expander: M7AExpander, user, config: UserEntry | M7AUserConfig | None
    ) -> None:
        super().__init__(expander, user, config)
        self.expander: M7AExpander = expander
        self._log_buffer: list[str] = []
        self._window: deque[str] = deque(maxlen=LOG_WINDOW_LINES)
        self._last_flush = 0.0

    def account(self) -> M7AUserConfig:
        config = self.user_config
        assert isinstance(config, M7AUserConfig), "账号配置类型错误"
        return config

    def target(self) -> RunTarget:
        config = self.account()
        return RunTarget(
            kind=config.Info.TargetKind,
            task=config.Info.Task,
            workflow=config.Info.Workflow,
            account=config.Info.Account,
        )

    async def main_logic(self) -> None:
        config = self.account()
        target = self.target()
        root = Path(self.expander.script_config.Info.Path)
        run_config = self.expander.script_config.Run
        attempts = max(1, int(run_config.RunTimesLimit))
        attempt_timeout = float(run_config.RunTimeLimit) * 60
        hard_deadline = time.monotonic() + float(run_config.HardTimeLimit) * 60
        label = target.describe()

        await self._push(f"账号「{config.Info.Name}」开始运行三月七{label}")
        last: RunResult | None = None
        for attempt in range(1, attempts + 1):
            if self.expander.stop_event.is_set():
                break
            remaining = hard_deadline - time.monotonic()
            if remaining <= 0:
                await self._push("已到单账号总时限，停止重试")
                break
            if attempt > 1:
                await self._push(f"第 {attempt}/{attempts} 次尝试：{label}")
            result = await run_target(
                root,
                target,
                timeout_seconds=min(attempt_timeout, remaining),
                on_line=self._output_line,
                stop_event=self.expander.stop_event,
            )
            last = result
            if result.success:
                break
            if result.stopped:
                break
            retryable = is_retryable_exit(result.returncode) or result.timed_out
            if not retryable or attempt >= attempts:
                break
            if result.returncode == EXIT_BUSY:
                delay = BUSY_RETRY_DELAY_SECONDS
            else:
                delay = min(30.0, 5.0 * attempt)
            await self._push(f"{result.message}，{delay:.0f} 秒后重试")
            if await self._sleep_or_stop(delay):
                break

        await self._flush_log()
        user_stopped = self.expander.stop_event.is_set()
        if (
            user_stopped
            and (last is None or not last.success)
            and not (last is not None and last.stop_unconfirmed)
        ):
            # 停止发生在运行中或重试等待中：任何一次未成功的尝试都不算任务失败。
            if last is not None:
                # 已经跑过一次上游时同步写回运行编号，别让界面继续显示上一次的编号。
                config.Data.LastRunId = last.run_id
            config.Data.LastStatus = "已取消"
            config.Data.LastError = ""
            config.Data.LastFinishedAt = now_iso()
            await config.commit()
            await self._push(f"账号「{config.Info.Name}」{label}已停止")
            await self.expander.record_user_state(
                self.user_info, status="已取消", reason="用户停止"
            )
            if last is not None:
                # 与 _finish_result 的取消路径一致：通知里标成「已取消」，
                # 但保留最后一次尝试的消息便于排查。
                await send_result(
                    user_config=config,
                    account_name=config.Info.Name,
                    target=label,
                    result=replace(
                        last,
                        success=False,
                        stopped=True,
                        stop_unconfirmed=False,
                        message=last.message or "用户停止",
                    ),
                )
            return
        if last is None:
            # 总时限在第一次尝试前就耗尽。
            await self.expander.record_user_state(
                self.user_info, status="异常", reason="已到单账号总时限，未开始运行"
            )
            return
        await self._finish_result(last, label)

    async def _finish_result(self, result: RunResult, label: str) -> None:
        config = self.account()
        config.Data.LastRunId = result.run_id
        config.Data.LastStatus = (
            "完成" if result.success else "已取消" if result.stopped else "异常"
        )
        config.Data.LastError = (
            "" if result.success else (result.error or result.message)[:500]
        )
        config.Data.LastFinishedAt = now_iso()
        await config.commit()

        if result.success:
            await self._push(f"账号「{config.Info.Name}」{label}执行完成")
            await self.expander.record_user_state(
                self.user_info, status="完成", reason="执行完成"
            )
        elif result.stopped:
            await self._push(f"账号「{config.Info.Name}」{label}已停止")
            await self.expander.record_user_state(
                self.user_info, status="已取消", reason="用户停止"
            )
        else:
            reason = (result.error or result.message or "执行失败").strip()
            await self._push(f"账号「{config.Info.Name}」{label}执行失败：{reason}")
            await self.expander.record_user_state(
                self.user_info, status="异常", reason=reason
            )
        await send_result(
            user_config=config,
            account_name=config.Info.Name,
            target=label,
            result=result,
        )

    async def _output_line(self, line: str) -> None:
        """上游输出按节流批量写调度台。

        由运行器按行等待：写日志的背压直接作用在读流上，不产生游离任务。
        """

        text = line.rstrip()
        if not text.strip():
            return
        self._log_buffer.append(text)
        now = time.monotonic()
        if now - self._last_flush >= FLUSH_INTERVAL_SECONDS:
            await self._flush_log(now)

    async def _flush_log(self, now: float | None = None) -> None:
        """把缓冲并入滚动窗口后整段写回。

        调度台日志是固定长度的滚动窗口：逐行拼接会让字符串随运行时长无限增长，
        每次提交都复制全文，长时间任务会变成 O(n²) 并拖慢读流。
        """

        if not self._log_buffer:
            self._last_flush = time.monotonic()
            return
        self._window.extend(self._log_buffer)
        self._log_buffer.clear()
        self._last_flush = time.monotonic() if now is None else now
        await self._write_window()

    async def _write_window(self) -> None:
        try:
            await self.script_info.set_log("\n".join(self._window))
        except Exception as error:  # noqa: BLE001 - 日志失败不改变任务结果
            logger.warning(f"三月七日志写入调度台失败：{error}")

    async def _push(self, message: str) -> None:
        """立即写一行流程日志（开始、结束、失败原因等关键节点）。"""

        self._window.extend(self._log_buffer)
        self._log_buffer.clear()
        self._window.append(message)
        self._last_flush = time.monotonic()
        await self._write_window()

    async def _sleep_or_stop(self, seconds: float) -> bool:
        """可被停止打断的等待；返回是否被停止。"""

        try:
            await asyncio.wait_for(self.expander.stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return False
        return True


__all__ = ["M7AWorker"]
