"""安装、更新与安装目录定位。"""

from .discover import UpdateDiscoveryError
from .paths import (
    InstallEntry,
    agent_cli,
    game_cli,
    launcher,
    load_installs,
    read_version,
    require_install,
    require_install_dir,
)
from .update import (
    UpdateOutcome,
    check_update,
    install_fresh,
    install_update,
    recover_pending,
)

__all__ = [
    "InstallEntry",
    "UpdateDiscoveryError",
    "UpdateOutcome",
    "agent_cli",
    "check_update",
    "game_cli",
    "install_fresh",
    "install_update",
    "launcher",
    "load_installs",
    "read_version",
    "recover_pending",
    "require_install",
    "require_install_dir",
]
