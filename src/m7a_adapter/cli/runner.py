"""用上游 ``m7a.exe`` 运行一个任务或流程，并给出可判定的结果。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from auto_mas_core.host.utils import get_logger

from m7a_adapter.cli import probe
from m7a_adapter.cli.errors import (
    EXIT_BUSY,
    EXIT_ELEVATION_FAILED,
    EXIT_FAILED,
    EXIT_FIRST_RUN_REQUIRED,
    EXIT_OK,
    EXIT_STOPPED,
    EXIT_USAGE,
    M7ACliError,
    exit_reason,
)
from m7a_adapter.cli.process import RawProcessResult, base_env, run_raw
from m7a_adapter.installation.paths import agent_cli

logger = get_logger("三月七运行")

STOP_GRACE_SECONDS = 60.0
CONTROL_TIMEOUT_SECONDS = 30.0
STOP_LOOKUP_ATTEMPTS = 4
STOP_LOOKUP_DELAY_SECONDS = 1.5
TAIL_LINES = 60

_SUCCESS_STATUS = {"success"}


@dataclass(frozen=True)
class RunTarget:
    """一次运行要交给上游的目标。"""

    kind: Literal["Task", "Workflow"] = "Task"
    task: str = "main"
    workflow: str = ""
    account: str = ""

    def validate(self) -> None:
        if self.kind == "Workflow":
            if not self.workflow.strip():
                raise M7ACliError("尚未选择三月七流程")
            return
        if not self.task.strip():
            raise M7ACliError("尚未选择三月七任务")
        if self.account and self.account.strip() == "all":
            return

    def describe(self) -> str:
        if self.kind == "Workflow":
            return f"流程「{self.workflow}」"
        label = f"任务「{self.task}」"
        if self.account and self.account != "all":
            label += f"（账号 {self.account}）"
        elif self.account == "all":
            label += "（全部账号轮流）"
        return label

    def cli_args(self) -> list[str]:
        """固定参数：不执行上游「完成后操作」、不等待按键、末行输出运行记录。"""

        common = ["--after-finish", "None", "--non-interactive", "--json"]
        if self.kind == "Workflow":
            return ["--workflow-name", self.workflow.strip(), *common]
        args = [self.task.strip(), *common]
        account = self.account.strip()
        if account:
            args.extend(["--account", account])
        return args


@dataclass
class RunResult:
    """一次运行的用户可见结论。"""

    success: bool
    returncode: int
    run_id: str = ""
    status: str = ""
    reason: str = ""
    error: str = ""
    message: str = ""
    tail: list[str] = field(default_factory=list)
    stopped: bool = False
    timed_out: bool = False
    #: 已请求停止但未能确认上游退出：既不是成功也不是已取消，必须报异常。
    stop_unconfirmed: bool = False
    record: dict[str, Any] = field(default_factory=dict)


def _last_record(text: str) -> dict[str, Any] | None:
    """从 stdout 末尾找出运行记录 JSON；只认对象行，忽略普通日志。"""

    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if isinstance(payload, dict) and "run_id" in payload:
            return payload
    return None


def _tail(lines: list[str]) -> list[str]:
    return [line for line in lines if line.strip()][-TAIL_LINES:]


async def _upstream_run_id(root: Path) -> str:
    """上游当前正在运行的编号；查询失败按「没在跑」处理（不阻塞结论）。"""

    try:
        snapshot = await probe.status_fresh(root)
    except Exception as error:  # noqa: BLE001 - 查询失败时不做额外判断
        logger.warning(f"读取三月七当前运行失败：{error}")
        return ""
    active = snapshot.active_run or {}
    return str(active.get("run_id") or "")


async def request_stop(
    root: Path, *, on_run_id: Callable[[str], None] | None = None
) -> bool:
    """向上游发送停止指令；返回是否已发出。

    提权运行的任务会先启动管理员进程再进入 active 状态，刚启动就收到停止时
    可能还没有运行编号，因此短暂重试几次。

    ``on_run_id`` 收到锁持有者的运行编号。它就是本次 ``m7a.exe`` 的根运行，
    「全部账号轮流」的父任务也在这个编号上；取消后结算只能按它匹配记录，
    因为 ``--status`` 的 ``recent_runs`` 摘要不带 ``parent_run_id``，无法事后
    区分根记录和子账号记录。
    """

    run_id = ""
    for attempt in range(STOP_LOOKUP_ATTEMPTS):
        run_id = await _upstream_run_id(root)
        if run_id:
            break
        if attempt + 1 < STOP_LOOKUP_ATTEMPTS:
            await asyncio.sleep(STOP_LOOKUP_DELAY_SECONDS)
    if not run_id:
        logger.warning("三月七没有报告正在运行的任务，无法发送停止指令")
        return False
    if on_run_id is not None:
        on_run_id(run_id)
    result = await run_raw(
        agent_cli(root),
        ["--control", run_id, "stop"],
        cwd=root,
        env=base_env(),
        timeout=CONTROL_TIMEOUT_SECONDS,
    )
    if result.returncode != EXIT_OK:
        logger.warning(
            f"三月七停止指令未确认（退出码 {result.returncode}）："
            f"{(result.stdout or result.stderr).strip()[:300]}"
        )
        return False
    return True


def _judge(
    raw: RawProcessResult, record: dict[str, Any] | None, *, stop_requested: bool
) -> RunResult:
    """把退出码与运行记录合成为结论。任何不确定都不得判成功。"""

    rc = raw.returncode
    status = str((record or {}).get("status") or "")
    reason = str((record or {}).get("reason") or "")
    error = str((record or {}).get("error") or "")
    run_id = str((record or {}).get("run_id") or "")

    tail = _tail(raw.stdout.splitlines() + raw.stderr.splitlines())
    base = RunResult(
        success=False,
        returncode=rc,
        run_id=run_id,
        status=status,
        reason=reason,
        error=error,
        tail=tail,
        stopped=False,
        timed_out=raw.timed_out and not stop_requested,
        record=dict(record or {}),
    )

    if rc == EXIT_OK and status in _SUCCESS_STATUS and not raw.timed_out:
        base.success = True
        base.message = "执行完成"
        return base
    if raw.timed_out:
        if stop_requested:
            base.message = "已请求停止，但三月七未在期限内确认退出"
            base.stop_unconfirmed = True
        else:
            base.message = "运行超时，已终止三月七进程"
        return base
    if stop_requested:
        # 用户要求停止且上游已退出：无论退出码是 6 还是被终止，都按「已取消」收尾，
        # 不能记成任务失败。
        base.stopped = True
        base.message = "已停止"
        return base
    if rc == EXIT_OK and record is None:
        # 旧版或异常路径没有运行记录：不能凭退出码判成功。
        base.message = "三月七退出码为 0，但没有返回运行记录，无法确认任务成功"
        return base
    if rc == EXIT_OK and status and status not in _SUCCESS_STATUS:
        base.message = f"三月七运行状态为「{status}」，未判定为成功"
        return base
    if rc == EXIT_STOPPED:
        # 上游自己报告被停止（用户停止或上游内部停止），都按「已取消」收尾。
        base.stopped = True
        base.message = "已停止"
        return base
    if rc == EXIT_BUSY:
        base.message = exit_reason(rc)
        return base
    if rc == EXIT_FIRST_RUN_REQUIRED:
        base.message = exit_reason(rc)
        return base
    if rc == EXIT_ELEVATION_FAILED:
        base.message = exit_reason(rc)
        return base
    detail = error or (tail[-1] if tail else "")
    reason_text = exit_reason(rc) if rc in (EXIT_FAILED, EXIT_USAGE) else ""
    if detail:
        base.message = (
            f"{reason_text}（退出码 {rc}）：{detail}"
            if reason_text
            else f"执行失败（退出码 {rc}）：{detail}"
        )
    else:
        base.message = (
            f"{reason_text}（退出码 {rc}）"
            if reason_text
            else f"执行失败（退出码 {rc}）"
        )
    return base


async def run_target(
    root: Path | str,
    target: RunTarget,
    *,
    timeout_seconds: float,
    on_line: Callable[[str], Awaitable[None] | None] | None = None,
    stop_event: asyncio.Event | None = None,
    on_run_id: Callable[[str], None] | None = None,
) -> RunResult:
    """运行一次目标；调用方负责安装目录校验与总时限。

    ``stop_event`` 仅保留给测试与兼容调用；生产路径的停止走宿主取消，
    由 ``run_raw`` 的取消清理请上游收尾并回收进程树。

    ``on_run_id`` 在发出停止指令时收到本次运行的根编号；取消打断了本次调用
    时，调用方要用它匹配上游运行记录，不能按时间猜。
    """

    root = Path(root)
    target.validate()
    executable = agent_cli(root)
    if not executable.is_file():
        raise M7ACliError(
            f"安装目录缺少 {executable.name}，请先在「基本信息」里更新三月七"
        )

    args = target.cli_args()
    logger.info(f"三月七启动：{executable.name} {' '.join(args)}")

    raw = await run_raw(
        executable,
        args,
        cwd=root,
        env=base_env(),
        timeout=timeout_seconds,
        on_line=on_line,
        stop_event=stop_event,
        # 停止与超时都先请上游自己收尾：杀入口进程停不掉它拉起的管理员进程。
        on_stop_requested=lambda: request_stop(root, on_run_id=on_run_id),
        stop_grace=STOP_GRACE_SECONDS,
        # 用户停止走宿主取消，不会经过 stop_event 分支；取消清理的宽限必须
        # 与普通停止一致，不能退回到 25 秒默认值就杀进程。
        cancel_stop_budget=STOP_GRACE_SECONDS,
    )
    record = _last_record(raw.stdout)
    result = _judge(raw, record, stop_requested=raw.stop_requested)
    if raw.stop_requested or raw.timed_out:
        still_running = await _upstream_run_id(root)
        if still_running:
            # 本地入口已退出，但上游任务仍在跑：如实报告，不谎称已停止/已结束。
            result.success = False
            result.stopped = False
            result.stop_unconfirmed = True
            result.message = (
                f"已请求停止，但三月七仍在运行（{still_running}）；"
                "请打开三月七确认并停止该任务"
            )
    if result.run_id:
        logger.info(
            f"三月七运行 {result.run_id} 结束：{result.status or 'unknown'}"
            f"（退出码 {raw.returncode}）"
        )
    probe.invalidate(root)
    return result
