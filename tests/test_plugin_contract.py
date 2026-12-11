"""插件声明、发行元数据与三语词表契约。"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest
from auto_mas_core import UiVisibility

from m7a_adapter import PLUGIN


def _package_dir() -> Path:
    """按实际导入位置取包目录：源码模式为 src/，wheel 冒烟为安装目录。

    发行物是否真的带上词表、图标与许可，只能按导入位置验证，
    读 ``src/`` 会掩盖打包缺件。
    """

    import m7a_adapter

    assert m7a_adapter.__file__ is not None
    return Path(m7a_adapter.__file__).resolve().parent


def test_declaration_is_single_account_without_game_binding() -> None:
    decl = PLUGIN.decl
    assert PLUGIN.script_type_key == "M7A"
    assert decl is not None
    assert decl.script_type.__name__ == "M7AConfig"
    assert decl.user_type.__name__ == "M7AUserConfig"
    assert decl.plan_type is None
    # 新契约：不绑定游戏由配置 UI 显隐声明，宿主据此隐藏入口并跳过设备申请。
    assert (
        PLUGIN.decl.script_type()._ui_visibility("game", "game_id") == UiVisibility.HIDE
    )
    assert (
        PLUGIN.decl.user_type()._ui_visibility("game", "game_id") == UiVisibility.HIDE
    )
    # 只声明自动代理；配置/查看模式的 GUI 由三月七自己提供。
    assert [mode.value for mode in decl.supported_modes] == ["AutoProxy"]


def test_plugin_exports_entrypoint() -> None:
    import m7a_adapter

    assert m7a_adapter.PLUGIN is m7a_adapter.Plugin
    assert issubclass(PLUGIN, object)
    assert PLUGIN.__name__ == "Plugin"
    # 三期合规已移除协议号门禁（#2528），包根导出仅为兼容保留。
    assert str(m7a_adapter.PLUGIN_API_VERSION).split(".", 1)[0] == "6"


def test_pyproject_metadata_matches_market_contract() -> None:
    data = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(
            encoding="utf-8"
        )
    )
    project = data["project"]
    assert project["name"] == "auto-mas-m7a-adapter"
    assert "auto-mas-plugin" in project["keywords"]
    assert "auto-mas-id:m7a_adapter" in project["keywords"]
    assert project["readme"]["file"] == "README.md"
    # 发行包必须带词表、图标和上游许可。
    package_data = data["tool"]["setuptools"]["package-data"]["m7a_adapter"]
    assert "i18n/*.json" in package_data
    assert "licenses/*.txt" in package_data


def test_readme_market_metadata_has_three_languages() -> None:
    text = (Path(__file__).resolve().parents[1] / "README.md").read_text(
        encoding="utf-8"
    )
    start = text.index("<!-- auto-mas:i18n")
    end = text.index("-->", start)
    payload = json.loads(text[start + len("<!-- auto-mas:i18n") : end])
    for key in ("display_name_i18n", "description_i18n", "tags_i18n"):
        assert set(payload[key]) == {"zh_CN", "en", "ja"}


@pytest.mark.parametrize("locale", ["zh-CN", "en-US", "ja-JP"])
def test_i18n_key_sets_are_identical(locale: str) -> None:
    directory = _package_dir() / "i18n"
    files = sorted(directory.glob("*.json"))
    assert [path.stem for path in files] == ["en-US", "ja-JP", "zh-CN"]
    reference = set(json.loads(files[2].read_text(encoding="utf-8")))
    current = set(
        json.loads((directory / f"{locale}.json").read_text(encoding="utf-8"))
    )
    assert current == reference
    assert all(key.startswith("plugins.m7a_adapter.") for key in reference)
    # 声明式表单依赖这些标签键，缺失会退化成字段名。
    for key in (
        "plugins.m7a_adapter.script.config.Info.Path.label",
        "plugins.m7a_adapter.script.config.Action.Update.label",
        "plugins.m7a_adapter.user.config.Info.Task.label",
        # 虚拟字段也会渲染在表单里，缺标签会在非中文界面显示原始字段名。
        "plugins.m7a_adapter.user.config.Info.InstallPath.label",
    ):
        assert key in reference
    # 分组标题走 plugins.<id>.config.<Group>.label（与字段键不同子树）。
    for key in (
        "plugins.m7a_adapter.config.Info.label",
        "plugins.m7a_adapter.config.Action.label",
        "plugins.m7a_adapter.config.Run.label",
        "plugins.m7a_adapter.config.Update.label",
        "plugins.m7a_adapter.config.Data.label",
        "plugins.m7a_adapter.config.Notify.label",
    ):
        assert key in reference


def test_i18n_generator_reproduces_committed_catalogs() -> None:
    """词表由 scripts/gen_i18n.py 生成；生成器漏键时这里立即失败。

    仓库把该脚本当作词表的唯一来源，手工补词条却不改生成器会在下次生成时
    被静默覆盖，所以逐字节比对生成结果与实际出货的词表（源码或 wheel）。
    """

    import importlib.util

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "gen_i18n", root / "scripts/gen_i18n.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for filename, index in (("zh-CN", 0), ("en-US", 1), ("ja-JP", 2)):
        path = _package_dir() / "i18n" / f"{filename}.json"
        assert path.read_text(encoding="utf-8") == module.render(index), (
            f"{filename}.json 与 scripts/gen_i18n.py 不一致；请先更新生成器再重跑"
        )


@pytest.mark.parametrize("locale", ["zh-CN", "en-US", "ja-JP"])
def test_host_i18n_parser_accepts_every_catalog(locale: str) -> None:
    """宿主把扁平键展开成消息树：任一分组标题与子键共享节点都会启动失败。

    直接用宿主自己的解析器验证，避免再出现
    ``plugins.<id>.<scope>.config.Info`` 与 ``...config.Info.Name.label`` 冲突。
    """

    from app.core.i18n import PluginResourceManager

    path = _package_dir() / "i18n" / f"{locale}.json"
    tree = PluginResourceManager._parse_catalog(
        path.read_bytes(), filename=str(path), prefix="plugins.m7a_adapter"
    )
    assert set(tree) == {"plugins"}
    plugin = tree["plugins"]["m7a_adapter"]
    # 市场元数据与两层配置键都必须在树里；分组标题是 ``config.<Group>.label``。
    assert isinstance(plugin["name"], str)
    assert isinstance(plugin["config"]["Info"]["label"], str)
    assert isinstance(plugin["script"]["config"]["Info"]["Path"]["label"], str)
    assert isinstance(plugin["user"]["config"]["Info"]["Task"]["label"], str)


def test_every_ui_group_has_a_title_key() -> None:
    """插件前端会渲染的分组都要有标题键，否则界面直接显示英文分组名。"""

    from auto_mas_core import Config

    from m7a_adapter.config import M7AConfig, M7AUserConfig

    M7AConfig.related_config = {
        "PlanConfig": Config.PlanConfig,
        "games": Config.GameConfig,
    }
    M7AUserConfig.related_config = M7AConfig.related_config
    keys = set(
        json.loads((_package_dir() / "i18n/zh-CN.json").read_text(encoding="utf-8"))
    )
    host_titles = {"Info"}  # 宿主公共词表已提供 core.edit.basicInfo
    rendered = {
        M7AConfig: {"Info", "Action", "Run", "Update"},
        M7AUserConfig: {"Info", "Manage", "Notify"},
    }
    for entry, groups in rendered.items():
        for group in groups:
            if group in host_titles:
                continue
            assert f"plugins.m7a_adapter.config.{group}.label" in keys, (
                f"{entry.__name__} 分组 {group} 缺少标题键"
            )
    # 插件前端面板文案走 plugins.<id>.panel.*。
    for key in ("pickFolder", "editHostingSettings", "saveFailed", "actionFailed"):
        assert f"plugins.m7a_adapter.panel.{key}" in keys


def test_icon_and_upstream_license_are_shipped() -> None:
    package = _package_dir()
    assert (package / "auto_mas_icon.png").is_file()
    assert (package / "py.typed").is_file()
    licenses = package / "licenses"
    assert (licenses / "ICON-NOTICE.txt").is_file()
    assert (licenses / "March7thAssistant-GPL-3.0.txt").is_file()
