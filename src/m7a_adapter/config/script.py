"""托管配置：安装目录、运行时限、更新源与声明式动作按钮。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, ClassVar, Literal

from auto_mas_core import (
    STANDARD_BLOCKED_DIRS,
    ConfigCollection,
    ConfigGroup,
    ScriptEntry,
    Trigger,
    UiVisibility,
    Virtual,
    collection,
    encrypted,
    path_policy,
    trigger,
    trigger_field,
    ui,
    ui_visibility,
    virtual_field,
)
from auto_mas_core.host.models_config_shared import none_as
from pydantic import Field

from .user import M7AUserConfig

# 首次安装时目录可以还不存在，所以不能用 FolderPath（它要求目录已存在）。
InstallFolder = Annotated[
    Path | None,
    path_policy(kind="folder", must_exist=False, blocked_dirs=STANDARD_BLOCKED_DIRS),
]


class M7AConfig(ScriptEntry):
    """三月七小助手托管：一个安装目录 + 一组账号。"""

    ui_auto_save: ClassVar[bool] = True
    related_config: ClassVar = {}
    # 托管页由插件前端 ``ui/script.js`` 排版（同排字段与行内按钮），
    # 不再声明旧版 ``ui_blocks``；前端不可用时宿主回退到声明式表单。

    class InfoFields(ConfigGroup):
        Name: str = Field(default="新三月七托管", description="托管名称")

        Path: InstallFolder = Field(
            default_factory=lambda: None,
            description="三月七小助手的安装目录（含 m7a.exe 与 March7th Assistant.exe）；首次安装可选空文件夹",
        )

        InstalledVersion: Annotated[str, ui(visibility=UiVisibility.DISABLE)] = Field(
            default="", description="从安装目录读取的上游版本"
        )

    Info: InfoFields = Field(default_factory=InfoFields)  # pyright: ignore[reportIncompatibleVariableOverride]

    class RunFields(ConfigGroup):
        RunTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default=60, description="单次运行的超时限制（分钟）"
        )

        RunTimesLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default=2, description="失败任务的最大尝试次数（含首次）"
        )

        HardTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default=120, description="单账号运行总时限（分钟），包含全部重试"
        )

    Run: RunFields = Field(default_factory=RunFields)

    class UpdateFields(ConfigGroup):
        AutoUpdateMode: Literal["Off", "BeforeRun"] = Field(
            default="BeforeRun",
            description="运行前的自动更新：Off 关闭，BeforeRun 在任务开始前检查、下载并安装",
        )

        Source: Literal["GitHub", "MirrorChyan"] = Field(
            default="GitHub",
            description="下载源：GitHub 直连，或 Mirror 酱（需填写 CDK）。版本检查恒走 Mirror 酱免 CDK 接口",
        )

        Channel: Literal["stable", "beta"] = Field(
            default="stable", description="三月七更新渠道"
        )

        MirrorChyanCDK: Annotated[str, encrypted()] = Field(
            default_factory=lambda: "",
            description="Mirror 酱 CDK；选择 Mirror 酱作为下载源时必填",
        )

        LastResult: Annotated[str, ui(visibility=UiVisibility.DISABLE)] = Field(
            default="", description="最近一次检查/更新的结果"
        )

    Update: UpdateFields = Field(default_factory=UpdateFields)

    class ActionFields(ConfigGroup):
        Discover: Trigger = trigger(
            timeout=120, description="查找本机已登记的三月七安装并填入安装目录"
        )

        CheckUpdate: Trigger = trigger(
            timeout=300, description="检查三月七是否有新版本"
        )

        Update: Trigger = trigger(
            timeout=3600, description="下载并安装三月七更新（有任务运行时会被拒绝）"
        )

    Action: ActionFields = Field(default_factory=ActionFields)

    users: ConfigCollection[M7AUserConfig] = collection(M7AUserConfig)  # pyright: ignore[reportIncompatibleVariableOverride]

    class Metadata(ScriptEntry.Info):
        # 宿主运行时读 info.name；改为虚拟字段，始终跟随托管名称。
        name: Virtual[str] = None  # pyright: ignore[reportIncompatibleVariableOverride]

    info: Metadata = Field(default_factory=Metadata)  # pyright: ignore[reportIncompatibleVariableOverride]

    @ui_visibility("game.game_id")
    def _game_visibility(self) -> UiVisibility:
        """游戏由三月七自己启动；MAS 不绑定、不切换、不校验游戏路径。"""

        return UiVisibility.HIDE

    @virtual_field("info.name")
    def plugin_name(self) -> str:
        """把托管名称提供给宿主运行时（任务名、日志与报告）。"""

        return self.Info.Name

    # ── 声明式动作 ──────────────────────────────────────────────────
    # 触发器处理器必须挂在本配置条目上（宿主按条目类扫描注册）。

    @trigger_field("Action.Discover")
    async def _discover_install(self) -> None:
        from m7a_adapter import actions

        await actions.discover_install(self)

    @trigger_field("Action.CheckUpdate")
    async def _check_update(self) -> None:
        from m7a_adapter import actions

        await actions.check_update(self)

    @trigger_field("Action.Update", finish_on_cancel=True)
    async def _apply_update(self) -> None:
        from m7a_adapter import actions

        await actions.apply_update(self)
