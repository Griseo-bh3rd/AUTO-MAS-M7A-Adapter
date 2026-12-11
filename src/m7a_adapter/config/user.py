"""账号配置：只绑定上游账号与上游任务/流程，不保存账密、不代管切号。"""

from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal

from auto_mas_core import (
    ConfigGroup,
    PluginError,
    TagItem,
    Trigger,
    UiVisibility,
    UserEntry,
    Virtual,
    select,
    trigger,
    trigger_field,
    ui,
    ui_visibility,
    virtual_field,
)
from auto_mas_core.host.config import ConfigCollection, collection
from auto_mas_core.host.models_config_queue import Webhook
from pydantic import Field


def _tag(text: str, color: str) -> TagItem:
    return TagItem(text=text, color=color)


class M7AUserConfig(UserEntry):
    """三月七账号：绑定上游账号名/UID 与一个上游任务或流程。"""

    ui_auto_save: ClassVar[bool] = True
    related_config: ClassVar = {}
    # 账号页由插件前端 ``ui/user.js`` 排版（顶部托管入口）；
    # 不使用原生配置会话，也不提供游戏绑定。

    class InfoFields(ConfigGroup):
        Name: str = Field(default="新三月七账号", description="账号名称")

        Status: bool = Field(default=True, description="是否启用")

        RemainedDay: Annotated[int, Field(ge=-1, le=9999)] = Field(
            default=-1, description="剩余天数，-1 表示不限制"
        )

        Notes: str = Field(default="无", description="备注")

        TargetKind: Literal["Task", "Workflow"] = Field(
            default="Task",
            description="运行上游内置任务，或运行在三月七「流程编排」里保存的流程",
        )

        Task: Annotated[
            str,
            select(
                option_source="tasks",
                depends_on={"path": "Info.InstallPath"},
            ),
        ] = Field(
            default="main",
            description="上游任务 ID；main 为完整运行，routine 为日常。请先保存所属托管的安装目录",
        )

        Workflow: Annotated[
            str,
            select(
                option_source="workflows",
                depends_on={"path": "Info.InstallPath"},
            ),
        ] = Field(
            default="",
            description="上游流程名称（三月七「流程编排」中保存），流程不能按账号轮流",
        )

        Account: Annotated[
            str,
            select(
                option_source="accounts",
                depends_on={"path": "Info.InstallPath"},
            ),
        ] = Field(
            default="",
            description="上游账号：留空使用当前登录账号；all 让上游按轮流设置依次运行；也可填上游账号 UID 或名称",
        )

        # 由所属托管实时计算（不落盘、不可写）。任务/流程/账号三个下拉
        # 把它作为 depends_on 参数，所以必须是可随配置下发的虚拟字段。
        InstallPath: Virtual[str | None] = Field(
            default=None,
            description="所属托管的安装目录（只读，供下拉选项使用）",
        )

    Info: InfoFields = Field(default_factory=InfoFields)  # pyright: ignore[reportIncompatibleVariableOverride]

    @virtual_field("Info.InstallPath")
    def compute_Info_InstallPath(self) -> str:
        """沿账号 → 账号集合 → 托管读取安装目录；未激活或已删除时为空。"""

        users = self.parent
        script = users.parent if users is not None else None
        if script is None:
            return ""
        path = getattr(getattr(script, "Info", None), "Path", None)
        return str(path or "").strip()

    class DataFields(ConfigGroup):
        LastRunId: Annotated[str, ui(visibility=UiVisibility.DISABLE)] = Field(
            default="", description="最近一次上游运行编号"
        )

        LastStatus: Annotated[str, ui(visibility=UiVisibility.DISABLE)] = Field(
            default="", description="最近一次运行结果"
        )

        LastError: Annotated[str, ui(visibility=UiVisibility.DISABLE)] = Field(
            default="", description="最近一次失败原因"
        )

        LastFinishedAt: Annotated[str, ui(visibility=UiVisibility.DISABLE)] = Field(
            default="", description="最近一次结束时间（本地时间）"
        )

    Data: DataFields = Field(default_factory=DataFields)

    class ManageFields(ConfigGroup):
        """账号页的托管入口动作；由插件前端按钮调用，不在表单里单独渲染。"""

        ConfigureClient: Trigger = trigger(
            timeout=60, description="打开三月七图形界面，完成账号、流程与游戏路径配置"
        )

    Manage: ManageFields = Field(default_factory=ManageFields)

    class NotifyFields(ConfigGroup):
        Enabled: bool = Field(default=False, description="是否启用通知")

        IfSendStatistic: bool = Field(default=False, description="是否发送统计信息")

        IfSendMail: bool = Field(default=False, description="是否发送邮件")

        ToAddress: str = Field(default="", description="邮件接收地址")

        IfServerChan: bool = Field(default=False, description="是否启用 Server 酱")

        ServerChanKey: Annotated[str, ui(secret=True)] = Field(
            default="", description="Server 酱推送密钥"
        )

    Notify: NotifyFields = Field(default_factory=NotifyFields)

    Notify_CustomWebhooks: ConfigCollection[Webhook] = collection(Webhook)

    @virtual_field("Info.Tags")
    def compute_Info_Tags(self) -> list[TagItem] | str:
        """账号列表展示标签；不读取上游，只用已保存的运行结果。"""

        tags: list[TagItem] = []
        status = (self.Data.LastStatus or "").strip()
        if status:
            color = (
                "green" if status == "完成" else "red" if status == "异常" else "gray"
            )
            tags.append(_tag(f"上次：{status}", color))
        else:
            tags.append(_tag("尚未运行", "gray"))
        kind = "流程" if self.Info.TargetKind == "Workflow" else "任务"
        target = self.Info.Workflow if kind == "流程" else self.Info.Task
        if target:
            tags.append(_tag(f"{kind}：{target}", "blue"))
        return tags

    @ui_visibility("game.game_id")
    def _game_visibility(self) -> UiVisibility:
        """游戏由三月七自己启动；MAS 不为账号绑定或覆写游戏目标。"""

        return UiVisibility.HIDE

    @ui_visibility("Info.Task")
    def _task_visible(self) -> UiVisibility:
        return (
            UiVisibility.SHOW if self.Info.TargetKind == "Task" else UiVisibility.HIDE
        )

    @ui_visibility("Info.Workflow")
    def _workflow_visible(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if self.Info.TargetKind == "Workflow"
            else UiVisibility.HIDE
        )

    @ui_visibility("Info.Account")
    def _account_visible(self) -> UiVisibility:
        # 上游流程不支持 --account；流程模式隐藏账号选择，避免误导。
        return (
            UiVisibility.SHOW if self.Info.TargetKind == "Task" else UiVisibility.HIDE
        )

    @trigger_field("Manage.ConfigureClient")
    async def _configure_client(self) -> None:
        """账号页「配置三月七」：沿用所属托管的安装目录打开图形界面。"""

        from m7a_adapter import actions

        users = self.parent
        script = users.parent if users is not None else None
        if script is None or not getattr(script, "Info", None):
            raise PluginError("找不到所属托管，无法打开三月七")
        await actions.open_client(script)

    class Metadata(UserEntry.Info):
        name: Virtual[str] = None  # pyright: ignore[reportIncompatibleVariableOverride]
        enabled: Virtual[bool] = None  # pyright: ignore[reportIncompatibleVariableOverride]
        config_path: Virtual[str] = None  # pyright: ignore[reportIncompatibleVariableOverride]

    info: Metadata = Field(default_factory=Metadata)  # pyright: ignore[reportIncompatibleVariableOverride]

    @virtual_field("info.name")
    def plugin_name(self) -> str:
        """把账号名称提供给宿主账号列表与日志。"""

        return self.Info.Name

    @virtual_field("info.enabled")
    def plugin_enabled(self) -> bool:
        """把启用状态提供给宿主调度。"""

        return self.Info.Status

    @virtual_field("info.config_path")
    def plugin_config_path(self) -> str:
        """本专项不托管账号原生配置，返回空串。"""

        return ""

    @virtual_field("info.tags")
    def compute_tags(self) -> list[TagItem] | str:
        try:
            tags = self.compute_Info_Tags()
        except Exception as error:  # noqa: BLE001 - 标签失败不能拖垮账号列表
            return str(error)
        return tags if isinstance(tags, list) else []

    def display_target(self) -> str:
        """当前绑定的上游目标，用于日志和通知。"""

        if self.Info.TargetKind == "Workflow":
            return f"流程「{self.Info.Workflow}」"
        return f"任务「{self.Info.Task}」"

    def upstream_account(self) -> str:
        return str(self.Info.Account or "").strip()

    def to_target_payload(self) -> dict[str, Any]:
        """给运行器的最小参数集合，避免运行器依赖配置对象的内部结构。"""

        return {
            "kind": self.Info.TargetKind,
            "task": str(self.Info.Task or "").strip(),
            "workflow": str(self.Info.Workflow or "").strip(),
            "account": self.upstream_account(),
            "root": str(self.Info.InstallPath or "").strip(),
        }
