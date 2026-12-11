"""托管配置页动作的实现：查找安装、检查更新、安装更新、打开客户端。

入口是配置条目上的触发器方法（见 ``config/script.py``），这里只放业务，
不依赖插件实例，便于测试。

失败必须抛 :class:`auto_mas_core.PluginError`：宿主只对 ``ReportableError``
显示原文，其余异常在界面上只有类名（用户看到的就是「执行失败」）。
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TypeVar

from auto_mas_core import PluginError
from auto_mas_core.host.core import Config
from auto_mas_core.host.services import script_install
from auto_mas_core.host.utils import get_logger

from m7a_adapter.cli import probe
from m7a_adapter.config.script import M7AConfig
from m7a_adapter.installation import (
    UpdateOutcome,
    agent_cli,
    install_fresh,
    install_update,
    launcher,
    load_installs,
    read_version,
    require_install,
    require_install_dir,
)
from m7a_adapter.installation import (
    check_update as check_update_api,
)

logger = get_logger("三月七动作")

T = TypeVar("T")


async def _run_action(
    script: M7AConfig, action: str, perform: Callable[[], Awaitable[str]]
) -> str:
    """执行动作并把任何失败转成用户可读的插件错误，同时写进「最近结果」。"""

    try:
        message = await perform()
    except PluginError:
        raise
    except Exception as error:  # noqa: BLE001 - 统一转成界面可读的原因
        message = _readable(action, error)
        logger.opt(exception=True).warning(
            f"三月七{dict(ACTION_LABELS).get(action, action)}失败：{error}"
        )
        await _remember(script, message)
        raise PluginError(message, payload={"action": action}) from error
    await _remember(script, message)
    return message


ACTION_LABELS = {
    "discover": "查找安装",
    "check": "检查更新",
    "update": "更新",
    "open": "打开客户端",
}


def _readable(action: str, error: BaseException) -> str:
    text = str(error).strip() or type(error).__name__
    label = dict(ACTION_LABELS).get(action, action)
    return f"{label}失败：{text}"


async def _remember(script: M7AConfig, message: str) -> None:
    """把结果写进托管的只读状态；写失败不影响动作结论。"""

    try:
        script.Update.LastResult = message
        await script.commit()
    except Exception as error:  # noqa: BLE001 - 只读展示字段失败不应改变动作结果
        logger.warning(f"三月七动作结果写入失败：{error}")


async def discover_install(script: M7AConfig) -> str:
    """把最近使用的可用已登记安装写入托管。"""

    async def perform() -> str:
        candidates = [
            entry for entry in load_installs() if agent_cli(entry.path).is_file()
        ]
        if not candidates:
            raise RuntimeError("没有找到已登记的三月七安装，请手动选择安装目录")
        root = candidates[0].path
        script.Info.Path = root
        script.Info.InstalledVersion = read_version(root)
        await script.commit()
        probe.invalidate(root)
        message = f"已找到三月七安装：{root}"
        if len(candidates) > 1:
            others = "、".join(str(entry.path) for entry in candidates[1:])
            message += f"（另有登记：{others}；如需改用，请直接选择目录）"
        return message

    return await _run_action(script, "discover", perform)


async def check_update(script: M7AConfig) -> str:
    """只查版本；不下载、不改安装目录。"""

    async def perform() -> str:
        root = require_install(script.Info.Path)
        result = await check_update_api(
            root,
            source=script.Update.Source,
            channel=script.Update.Channel,
            cdk=script.Update.MirrorChyanCDK,
            proxy=Config.proxy,
        )
        script.Info.InstalledVersion = read_version(root)
        return result.message

    return await _run_action(script, "check", perform)


async def apply_update(script: M7AConfig) -> str:
    """下载并安装；持安装目录锁，空目录走首次安装。"""

    async def perform() -> str:
        # 首次安装时目录里可能还没有 m7a.exe，只要求目录可建。
        root = require_install_dir(script.Info.Path)
        download_dir = Path.cwd() / "data" / "m7a_update"
        with script_install.installation_access(root):
            outcome: UpdateOutcome = await _install(script, root, download_dir)
        script.Info.InstalledVersion = read_version(root)
        probe.invalidate(root)
        if outcome.blocking:
            raise RuntimeError(
                outcome.message or "更新未完成，安装目录可能处于中间状态"
            )
        return outcome.message or "已是最新版本"

    return await _run_action(script, "update", perform)


async def _install(script: M7AConfig, root: Path, download_dir: Path) -> UpdateOutcome:
    common = {
        "source": script.Update.Source,
        "channel": script.Update.Channel,
        "cdk": script.Update.MirrorChyanCDK,
        "proxy": Config.proxy,
        "download_dir": download_dir,
        "send_log": logger.info,
    }
    if agent_cli(root).is_file():
        return await install_update(root, **common)
    return await install_fresh(root, **common)


async def open_client(script: M7AConfig) -> str:
    """打开三月七图形界面；配置与登录由用户自己完成。"""

    async def perform() -> str:
        if sys.platform != "win32":
            raise RuntimeError("三月七只支持 Windows 桌面")
        if not script.Info.Path:
            raise RuntimeError("请先在「基本信息」里选择三月七安装目录并保存")
        root = require_install(script.Info.Path)
        executable = _client_executable(root)
        error = await asyncio.to_thread(_launch_with_manifest, executable, root)
        if error:
            raise RuntimeError(error)
        return f"已打开三月七：{root}"

    return await _run_action(script, "open", perform)


def _launch_with_manifest(executable: Path, root: Path) -> str:
    """经 ShellExecute 启动，让程序清单里的「需要管理员权限」正常触发 UAC。

    三月七的两个入口都要求管理员权限，后台进程直接 ``Popen`` 会得到
    ``WinError 740``（请求的操作需要提升）。这里返回空串表示已交给系统启动。
    """

    import ctypes

    shell32 = ctypes.windll.shell32
    # 返回值 <= 32 是 ShellExecute 的错误码（超过 32 表示成功）。
    result = shell32.ShellExecuteW(
        None,
        "open",
        str(executable),
        None,
        str(root),
        1,  # SW_SHOWNORMAL
    )
    if result <= 32:
        if result in (5, 31):  # 拒绝访问 / 需要提权而被取消
            return (
                f"启动 {executable.name} 需要管理员权限，UAC 未获批准；"
                "请在弹窗中选择「是」后重试"
            )
        return f"无法启动 {executable.name}（ShellExecute 返回 {result}）"
    return ""


def _client_executable(root: Path) -> Path:
    """优先图形界面，其次命令行宿主；都没有时说明安装不完整。"""

    for candidate in (launcher(root), root / "March7th Assistant.exe"):
        if candidate.is_file():
            return candidate
    raise RuntimeError(
        f"安装目录里没有 March7th Launcher.exe 或 March7th Assistant.exe：{root}"
    )


__all__ = [
    "apply_update",
    "check_update",
    "discover_install",
    "open_client",
]
