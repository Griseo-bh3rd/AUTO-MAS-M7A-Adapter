"""账号级结果通知：只构造内容，投递复用宿主 Notify。"""

from __future__ import annotations

from auto_mas_core.host.utils import get_logger
from auto_mas_core.notify import Notify, NotifyPayload

from m7a_adapter.cli.runner import RunResult

logger = get_logger("三月七通知")

_TAIL_LINES = 20


def build_result_payload(
    *, account_name: str, target: str, result: RunResult
) -> NotifyPayload:
    outcome = (
        "完成"
        if result.success
        else "已取消"
        if result.stopped
        else "未确认停止"
        if result.stop_unconfirmed
        else "失败"
    )
    title = f"三月七 · {account_name} · {outcome}"
    lines = [
        f"账号：{account_name}",
        f"目标：{target}",
        f"结果：{result.message or '未知'}",
    ]
    if result.run_id:
        lines.append(f"运行编号：{result.run_id}")
    if result.record.get("started_at"):
        lines.append(f"开始：{result.record['started_at']}")
    if result.record.get("ended_at"):
        lines.append(f"结束：{result.record['ended_at']}")
    error = (result.error or "").strip()
    if error:
        lines.append(f"原因：{error}")
    if not result.success and result.tail:
        tail = result.tail[-_TAIL_LINES:]
        lines.append("最近输出：")
        lines.extend(f"  {line}" for line in tail)
    return NotifyPayload(title=title, text="\n".join(lines))


async def send_result(
    *,
    user_config: object,
    account_name: str,
    target: str,
    result: RunResult,
) -> None:
    """按账号通知设置投递；失败只记日志，不改变任务结果。"""

    try:
        enabled = bool(getattr(getattr(user_config, "Notify", None), "Enabled", False))
    except Exception:  # noqa: BLE001 - 配置形态由宿主保证，这里只防意外
        enabled = False
    if not enabled:
        return
    payload = build_result_payload(
        account_name=account_name, target=target, result=result
    )
    try:
        await Notify.send_user(payload, user_config)  # type: ignore[arg-type]
    except Exception as error:  # noqa: BLE001 - 通知失败不影响任务结论
        logger.warning(f"三月七结果通知发送失败：{error}")
