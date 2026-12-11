"""三月七命令行交互的可预期失败与用户可读原因。"""

from __future__ import annotations

# 上游 m7a.exe 的退出码（main.py --help 的说明与 utils/runs.py 常量一致）。
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_FIRST_RUN_REQUIRED = 3
EXIT_BUSY = 4
EXIT_ELEVATION_FAILED = 5
EXIT_STOPPED = 6

EXIT_REASONS: dict[int, str] = {
    EXIT_OK: "成功",
    EXIT_FAILED: "任务失败",
    EXIT_USAGE: "参数错误，或当前不能按账号运行",
    EXIT_FIRST_RUN_REQUIRED: "三月七首次使用尚未确认，请先打开三月七图形界面由本人确认免责声明",
    EXIT_BUSY: "三月七已有任务在运行，本次未执行",
    EXIT_ELEVATION_FAILED: "未获得管理员权限：请在 UAC 弹窗中允许，或由用户本人开启三月七「免 UAC 运行」",
    EXIT_STOPPED: "任务被停止指令中止",
}


class M7AError(RuntimeError):
    """三月七交互失败的基类，消息直接展示给用户。"""


class M7ANotInstalled(M7AError):
    """安装目录不是有效的三月七安装。"""


class M7AUnsupported(M7AError):
    """当前环境不支持（例如非 Windows）。"""


class M7ACliError(M7AError):
    """命令行本身无法完成一次可判定结果的运行。"""


def exit_reason(returncode: int) -> str:
    return EXIT_REASONS.get(returncode, f"未知退出码 {returncode}")


def is_retryable_exit(returncode: int) -> bool:
    """只有任务失败、超时与上游忙值得重试；其余都是需要人处理的状态。"""

    return returncode in (EXIT_FAILED, EXIT_BUSY)
