"""三月七发行渠道的固定常量与资产选择。"""

from __future__ import annotations

from typing import Literal

MIRRORCHYAN_RID = "March7thAssistant"
GITHUB_REPO = "moesnow/March7thAssistant"
EXECUTABLE = "March7th Assistant.exe"
AGENT_CLI = "m7a.exe"
LAUNCHER = "March7th Launcher.exe"

SourceId = Literal["GitHub", "MirrorChyan"]
SOURCES: tuple[SourceId, ...] = ("GitHub", "MirrorChyan")

#: GitHub 资产名不带版本号；``kind`` 供上层判断是否需要 7z 解包。
ASSETS: tuple[tuple[str, str], ...] = (
    ("7z", "update.7z"),
    ("zip", "March7thAssistant_full.zip"),
)


def select_asset_name(
    *,
    can_extract_7z: bool,
) -> tuple[str, str]:
    """挑选要下载的资产，返回 ``(kind, 资产名)``。

    优先 ``update.7z``（体积约为全量包的四分之一），但需要 7z 解包器；
    没有解包器时退回 stdlib 能解的完整包。
    """

    for kind, name in ASSETS:
        if kind == "7z" and not can_extract_7z:
            continue
        return kind, name
    return ASSETS[-1]


__all__ = [
    "AGENT_CLI",
    "ASSETS",
    "EXECUTABLE",
    "GITHUB_REPO",
    "LAUNCHER",
    "MIRRORCHYAN_RID",
    "SOURCES",
    "SourceId",
    "select_asset_name",
]
