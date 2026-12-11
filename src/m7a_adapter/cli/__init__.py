"""与上游 m7a.exe 的命令行交互。"""

from . import probe
from .errors import (
    EXIT_BUSY,
    EXIT_FAILED,
    EXIT_FIRST_RUN_REQUIRED,
    EXIT_OK,
    EXIT_STOPPED,
    EXIT_USAGE,
    M7ACliError,
    M7AError,
    M7ANotInstalled,
    M7AUnsupported,
    exit_reason,
    is_retryable_exit,
)
from .runner import RunResult, RunTarget, request_stop, run_target

__all__ = [
    "EXIT_BUSY",
    "EXIT_FAILED",
    "EXIT_FIRST_RUN_REQUIRED",
    "EXIT_OK",
    "EXIT_STOPPED",
    "EXIT_USAGE",
    "M7ACliError",
    "M7AError",
    "M7ANotInstalled",
    "M7AUnsupported",
    "RunResult",
    "RunTarget",
    "exit_reason",
    "is_retryable_exit",
    "probe",
    "request_stop",
    "run_target",
]
