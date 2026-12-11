"""三月七专项：声明脚本类型与声明式路由。"""

from __future__ import annotations

from auto_mas_core import Config, ScriptAdapterPlugin, ScriptTypeDecl, TaskMode
from auto_mas_core.host.utils import get_logger

from m7a_adapter.api import router
from m7a_adapter.config.script import M7AConfig
from m7a_adapter.config.user import M7AUserConfig
from m7a_adapter.tasks.expander import M7AExpander

logger = get_logger("三月七插件")


class Plugin(ScriptAdapterPlugin):
    """一个安装目录、一组账号，运行交给上游 m7a.exe。"""

    script_type_key = "M7A"
    api_router = router
    decl = ScriptTypeDecl(
        script_type=M7AConfig,
        user_type=M7AUserConfig,
        plan_type=None,
        expander_class=M7AExpander,
        supported_modes=(TaskMode.AUTO_PROXY,),
        # 游戏由三月七自己启动；MAS 不绑定、不切换、不校验游戏路径。
        supports_game_binding=False,
        supports_account_game_override=False,
        first_account_mode="direct",
    )

    async def pre_enable(self) -> None:
        """配置激活前绑定账号/托管共享的关联集合，保持引用可恢复。"""

        refs = {"PlanConfig": Config.PlanConfig, "games": Config.GameConfig}
        M7AConfig.related_config = refs
        M7AUserConfig.related_config = refs


PLUGIN = Plugin
