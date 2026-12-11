"""托管与账号配置模型：默认值、显隐和隐藏安装路径。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from m7a_adapter.config import M7AConfig, M7AUserConfig


@pytest.fixture(autouse=True)
def _related_config():
    from app.core import Config

    refs = {"PlanConfig": Config.PlanConfig, "games": Config.GameConfig}
    M7AConfig.related_config = refs
    M7AUserConfig.related_config = refs
    yield


def test_script_defaults_match_thin_glue_contract() -> None:
    config = M7AConfig.model_validate({})
    assert config.Info.Name
    assert config.Info.Path is None
    assert config.Info.InstalledVersion == ""
    assert (config.Run.RunTimeLimit, config.Run.RunTimesLimit) == (60, 2)
    assert config.Run.HardTimeLimit == 120
    assert config.Update.AutoUpdateMode == "BeforeRun"
    assert config.Update.Source == "GitHub"
    assert config.Update.Channel == "stable"
    assert config.Update.MirrorChyanCDK == ""
    # 托管页只保留三个声明式动作；「配置三月七」移到账号页的托管入口。
    assert set(config.Action.model_fields) == {
        "Discover",
        "CheckUpdate",
        "Update",
    }


def test_script_does_not_expose_game_or_credential_fields() -> None:
    groups = set(M7AConfig.model_fields)
    assert "Game" not in groups
    assert "GameBinding" not in groups
    assert "users" in groups
    text = str(M7AConfig.model_json_schema())
    for forbidden in ("Password", "SRAPath", "GamePath"):
        assert forbidden not in text


def test_user_defaults_bind_a_task_not_credentials() -> None:
    user = M7AUserConfig.model_validate({})
    assert user.Info.TargetKind == "Task"
    assert user.Info.Task == "main"
    assert user.Info.Workflow == ""
    assert user.Info.Account == ""
    assert user.Info.InstallPath == ""
    assert user.Info.Status is True
    assert user.Info.RemainedDay == -1
    for forbidden in ("Password", "PasswordHash", "Id"):
        assert forbidden not in user.Info.model_fields


def test_user_ui_hides_fields_by_target_kind() -> None:
    task_user = M7AUserConfig.model_validate({})
    visible = {hint["field"] for hint in task_user.ui.hints["Info"]}
    assert {"Task", "Account"} <= visible
    assert "Workflow" not in visible

    workflow_user = M7AUserConfig.model_validate(
        {"Info": {"TargetKind": "Workflow", "Workflow": "每日"}}
    )
    visible = {hint["field"] for hint in workflow_user.ui.hints["Info"]}
    assert "Workflow" in visible
    # 上游流程不支持 --account，因此隐藏账号选择。
    assert "Task" not in visible
    assert "Account" not in visible


def test_user_tags_reflect_last_result_and_target() -> None:
    user = M7AUserConfig.model_validate(
        {"Info": {"Name": "A", "Task": "routine"}, "Data": {"LastStatus": "异常"}}
    )
    tags = user.compute_Info_Tags()
    assert isinstance(tags, list)
    texts = [item.text for item in tags]
    assert any("上次" in text for text in texts)
    assert any("任务" in text for text in texts)


def test_target_payload_only_carries_selection() -> None:
    user = M7AUserConfig.model_validate(
        {
            "Info": {
                "TargetKind": "Workflow",
                "Workflow": "每日",
                "Account": "all",
            }
        }
    )
    payload = user.to_target_payload()
    assert payload == {
        "kind": "Workflow",
        "task": "main",
        "workflow": "每日",
        "account": "all",
        # 冷态（未激活）没有父托管可查，安装目录为空。
        "root": "",
    }
    assert user.display_target() == "流程「每日」"


def test_action_triggers_are_bound_on_the_entry_class() -> None:
    """宿主按配置条目类扫描触发器；挂在插件类上不会被发现。"""

    specs = M7AConfig._cfg_trigger_specs
    # 宿主基类会带原生配置动作（action.*）；这里只校验本插件的三个触发器。
    assert {
        ("Action", "Discover"),
        ("Action", "CheckUpdate"),
        ("Action", "Update"),
    } <= set(specs)
    assert all(hasattr(M7AConfig, handler) for handler in specs.values())
    config = M7AConfig.model_validate({})
    components = {
        hint["field"]: hint["component"] for hint in config.ui.hints["Action"]
    }
    assert components == {
        "Discover": "button",
        "CheckUpdate": "button",
        "Update": "button",
    }
    # 账号页的托管入口同样挂在账号条目上。
    assert ("Manage", "ConfigureClient") in M7AUserConfig._cfg_trigger_specs


def test_trigger_fields_never_retain_a_value() -> None:
    """触发器只表达一次动作；配置里不保留任何用户写入的值。"""

    payload = M7AConfig.model_validate({}).model_dump(
        mode="json", context={"audience": "api"}
    )
    assert "Action" in payload
    assert set(payload["Action"]) == {
        "Discover",
        "CheckUpdate",
        "Update",
    }
    assert all(value is None for value in payload["Action"].values())


def test_pages_are_declared_by_plugin_frontend_not_ui_blocks() -> None:
    """托管/账号页由 ``ui/*.js`` 排版；旧版 ui_blocks 不再声明。"""

    assert M7AConfig.ui_blocks is None
    assert M7AUserConfig.ui_blocks is None
    manifest = json.loads(
        (
            Path(__file__).resolve().parents[1] / "src/m7a_adapter/ui/manifest.json"
        ).read_text(encoding="utf-8")
    )
    assert set(manifest["pages"]) == {"script", "user"}
    assert {
        (binding["surface"], binding["page"]) for binding in manifest["bindings"]
    } == {("script", "script"), ("user", "user")}
    ui_root = Path(__file__).resolve().parents[1] / "src/m7a_adapter/ui"
    for page in manifest["pages"].values():
        artifact = page["web"]
        assert artifact["panelApi"] == 2
        assert (ui_root / artifact["entry"]).is_file()
        for style in artifact["styles"]:
            assert (ui_root / style).is_file()
