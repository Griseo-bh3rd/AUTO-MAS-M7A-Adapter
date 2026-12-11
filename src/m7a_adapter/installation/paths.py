"""定位三月七安装目录、入口程序与版本。

只读上游登记文件与安装目录内容，不修改上游数据。
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from m7a_adapter.cli.errors import M7ANotInstalled, M7AUnsupported

AGENT_CLI = "m7a.exe"
GAME_CLI = "March7th Assistant.exe"
LAUNCHER = "March7th Launcher.exe"
_VERSION = re.compile(r"\d+(?:\.\d+)+(?:[-.][0-9A-Za-z.]+)?")


@dataclass(frozen=True)
class InstallEntry:
    """installs.json 里的一条登记。"""

    path: Path
    version: str = ""
    data_dir: str = ""
    last_seen: str = ""

    @property
    def label(self) -> str:
        version = f"（{self.version}）" if self.version else ""
        return f"{self.path}{version}"


def strip_windows_long_path(path: str) -> str:
    """去掉 ``\\\\?\\`` 前缀，便于比较与展示。"""

    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def registry_path() -> Path | None:
    """上游登记的安装列表位置；非 Windows 没有该习惯目录。"""

    if sys.platform != "win32":
        return None
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "March7thAssistant" / "installs.json"


def load_installs() -> list[InstallEntry]:
    """读取登记的安装；文件缺失或损坏时返回空列表，不抛出。"""

    path = registry_path()
    if path is None or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw = data.get("installs") if isinstance(data, dict) else None
    entries: list[InstallEntry] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        raw_path = str(item.get("path") or "").strip()
        if not raw_path:
            continue
        entries.append(
            InstallEntry(
                path=Path(strip_windows_long_path(raw_path)),
                version=str(item.get("version") or ""),
                data_dir=str(item.get("data_dir") or ""),
                last_seen=str(item.get("last_seen") or ""),
            )
        )
    # 上游按「最近使用在前」写入，但不要把顺序当契约：按登记时间显式排序。
    entries.sort(key=lambda entry: entry.last_seen, reverse=True)
    return entries


def require_install_dir(root: Path | str | None) -> Path:
    """校验目录可作为安装位置（Windows、父目录存在），不要求已装有三月七。

    首次安装允许目标目录尚未创建（由安装流程创建）；运行前仍须用
    :func:`require_install` 确认入口就绪。
    """

    if sys.platform != "win32":
        raise M7AUnsupported("三月七小助手只支持 Windows 桌面")
    if root is None or not str(root).strip():
        raise M7ANotInstalled("请先在「基本信息」里选择三月七安装目录并保存")
    path = Path(strip_windows_long_path(str(root).strip()))
    if path.exists() and not path.is_dir():
        raise M7ANotInstalled(f"三月七安装目录不是文件夹：{path}")
    if not path.exists() and not path.parent.is_dir():
        raise M7ANotInstalled(f"三月七安装目录的上级目录不存在：{path}")
    return path


def require_install(root: Path | str | None) -> Path:
    """校验安装目录并返回规范化路径。"""

    path = require_install_dir(root)
    if not agent_cli(path).is_file():
        if (path / GAME_CLI).is_file() or (path / LAUNCHER).is_file():
            raise M7ANotInstalled(
                f"安装目录缺少 {AGENT_CLI}，请先更新三月七到当前版本（「安装与更新 → 更新三月七」）：{path}"
            )
        raise M7ANotInstalled(f"这不是三月七安装目录：{path}")
    return path


def agent_cli(root: Path) -> Path:
    return root / AGENT_CLI


def game_cli(root: Path) -> Path:
    return root / GAME_CLI


def launcher(root: Path) -> Path:
    return root / LAUNCHER


def read_version(root: Path) -> str:
    """读取 ``assets/config/version.txt``；读不到返回空串。"""

    try:
        text = (root / "assets" / "config" / "version.txt").read_text(encoding="utf-8")
    except OSError:
        return ""
    match = _VERSION.search(text)
    return match.group(0) if match else ""


def normalized_version(value: str | None) -> str:
    return str(value or "").strip().lstrip("vV")


def same_version(left: str | None, right: str | None) -> bool:
    """比较版本标记；上游标签常带 ``v`` 前缀，安装目录里的标记不带。"""

    return normalized_version(left) == normalized_version(right)
