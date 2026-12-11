"""调度层：目标解析、重试、结果写回、停止与安装锁。

真实宿主配置与运行树；只替换上游进程与探测，不触碰真实三月七。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from auto_mas_core import TaskMode
from auto_mas_core.host.core import Config
from m7a_adapter.cli.probe import UpstreamStatus
from m7a_adapter.cli.runner import RunResult
from m7a_adapter.config.script import M7AConfig
from m7a_adapter.config.user import M7AUserConfig
from m7a_adapter.tasks.expander import M7AExpander
from m7a_adapter.tasks.worker import M7AWorker

from app.config import ConfigCollection, config_manager
from app.models.config import PlanEntry, QueueConfig, ScriptEntry


@pytest.fixture(autouse=True)
def _windows(monkeypatch):
    monkeypatch.setattr("m7a_adapter.installation.paths.sys.platform", "win32")


def _install_root(tmp_path: Path) -> Path:
    root = tmp_path / "m7a-install"
    (root / "assets" / "config").mkdir(parents=True)
    (root / "m7a.exe").write_bytes(b"fixture")
    (root / "March7th Assistant.exe").write_bytes(b"fixture")
    (root / "assets" / "config" / "version.txt").write_text(
        "v2026.12.10", encoding="utf-8"
    )
    return root


async def _collections(monkeypatch, root: Path):
    from app.models.config import GameEntry
    from app.models.config.plugin_emulator import EmulatorEntry

    monkeypatch.setattr(config_manager, "_collections", {})
    games = ConfigCollection[GameEntry].build([EmulatorEntry], name="games")
    await games.activate()
    monkeypatch.setattr(Config, "GameConfig", games)
    scripts = ConfigCollection[ScriptEntry].build([M7AConfig], name="ScriptConfig")
    await scripts.activate()
    plans = ConfigCollection[PlanEntry].build([PlanEntry], name="PlanConfig")
    await plans.activate()
    queues = ConfigCollection[QueueConfig].build([QueueConfig], name="QueueConfig")
    await queues.activate()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setattr(Config, "PlanConfig", plans)
    monkeypatch.setattr(Config, "QueueConfig", queues)
    M7AConfig.related_config = {"PlanConfig": plans, "games": Config.GameConfig}
    M7AUserConfig.related_config = M7AConfig.related_config
    sid = scripts.add(M7AConfig, payload={"Info": {"Name": "m7a", "Path": str(root)}})
    await scripts.commit()
    user_id = scripts[sid].users.add(
        M7AUserConfig,
        payload={"Info": {"Name": "甲", "Task": "routine", "Account": ""}},
    )
    await scripts[sid].users.commit()
    return scripts, sid, user_id


class _FakeTaskBase:
    """宿主运行节点的最小替身：记录状态与日志。"""

    def __init__(self, **info):
        self.info = SimpleNamespace(**info)
        self.status = info.get("status", "等待")
        self.log = ""
        self.uid = info.get("uid", "node")

    async def set_state(self, **fields):
        for key, value in fields.items():
            setattr(self.info, key, value)
            if key == "status":
                self.status = value

    async def set_log(self, text):
        self.log = text

    async def append_log(self, text):
        self.log += text

    async def commit(self):
        return None

    async def add_log_record(self, *args, **kwargs):
        return None


class _FakeScriptInfo(_FakeTaskBase):
    def __init__(self, config):
        super().__init__(status="等待")
        self._config = config
        self.current = SimpleNamespace(index=None, log="")
        self.users = {}

    @property
    def user_list(self):
        return list(self.users.values())


def _expander(monkeypatch, scripts, sid, root):
    script = scripts[sid]
    script_info = _FakeScriptInfo(script)
    task_info = _FakeTaskBase(uid="task", status="running")
    task_info.mode = TaskMode.AUTO_PROXY
    script_info.task_info = task_info
    expander = M7AExpander.__new__(M7AExpander)
    # 只构造调度需要的状态，不走宿主 TaskBase 初始化。
    expander.script_info = script_info
    expander.script_config = script
    expander.task_info = task_info
    expander.context = SimpleNamespace(with_params=lambda params: params)
    expander._entered = False
    expander._skipped = None
    expander.game_session = None
    expander._user_config = None
    expander._user_ticket = None
    expander.cancelled = False
    expander.error = None
    expander._access = __import__("contextlib").ExitStack()
    expander._stop_event = None
    expander._root = None
    expander._auto_update_done = True
    return expander, script_info, task_info


class _FakeUserNode:
    """TaskUserItem 的替身：记录状态、日志与用户锁调用。"""

    def __init__(self, user_entry) -> None:
        self.info = SimpleNamespace(
            user_id=str(user_entry.uid), name=user_entry.Info.Name, params={}
        )
        self.uid = str(user_entry.uid)
        self.status = "等待"
        self.log = ""
        self._log_records: list = []
        self._config_ref = lambda: user_entry

    async def set_state(self, **fields):
        for key, value in fields.items():
            if key == "status":
                self.status = value

    async def add_log_record(self, *args, **kwargs):
        self._log_records.append(args)

    async def commit(self):
        return None


def _user_node(user_entry) -> _FakeUserNode:
    return _FakeUserNode(user_entry)


@pytest.mark.asyncio
async def test_user_install_path_follows_parent_script(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    user = scripts[sid].users[user_id]
    # 账号页的安装路径是虚拟字段：始终跟随所属托管，不落盘。
    assert user.Info.InstallPath == str(root)
    other = tmp_path / "another"
    other.mkdir()
    scripts[sid].Info.Path = other
    await scripts[sid].commit()  # 激活态配置的字段写入先暂存，条目提交后才生效
    assert scripts[sid].users[user_id].Info.InstallPath == str(other)


@pytest.mark.asyncio
async def test_script_runtime_name_follows_managed_name(
    isolated_app_paths, monkeypatch, tmp_path
):
    """宿主运行时读 info.name；它必须与托管页设置的名称一致。"""

    root = _install_root(tmp_path)
    scripts, sid, _ = await _collections(monkeypatch, root)
    assert scripts[sid].info.name == "m7a"

    scripts[sid].Info.Name = "三月七"
    await scripts[sid].commit()
    assert scripts[sid].info.name == "三月七"


@pytest.mark.asyncio
async def test_user_manage_trigger_opens_parent_client(
    isolated_app_paths, monkeypatch, tmp_path
):
    """账号页「配置三月七」沿用所属托管的安装目录打开图形界面。"""

    from m7a_adapter import actions

    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    opened = []

    async def fake_open(script):
        opened.append(script.uid)
        return "已打开三月七"

    monkeypatch.setattr(actions, "open_client", fake_open)
    await scripts[sid].users[user_id]._configure_client()
    assert opened == [scripts[sid].uid]


@pytest.mark.asyncio
async def test_worker_retries_failed_run_then_succeeds(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    user_entry = scripts[sid].users[user_id]
    user_entry.Data.LastStatus = ""
    node = _user_node(user_entry)
    worker = M7AWorker(expander, node, user_entry)
    worker.user_info = node
    worker.script_info = script_info
    worker.task_info = task_info

    failures = [
        RunResult(success=False, returncode=1, message="执行失败（退出码 1）"),
        RunResult(success=True, returncode=0, run_id="run-2", status="success"),
    ]
    calls: list = []

    async def fake_run_target(root_path, target, **kwargs):
        calls.append(target)
        return failures.pop(0)

    async def fake_send_result(**kwargs):
        return None

    monkeypatch.setattr("m7a_adapter.tasks.worker.run_target", fake_run_target)
    monkeypatch.setattr("m7a_adapter.tasks.worker.send_result", fake_send_result)
    monkeypatch.setattr("m7a_adapter.tasks.worker.BUSY_RETRY_DELAY_SECONDS", 0.0)
    worker._sleep_or_stop = AsyncMock(return_value=False)

    await worker.main_logic()
    assert len(calls) == 2
    assert calls[0].task == "routine"
    assert node.status == "完成"
    assert user_entry.Data.LastRunId == "run-2"
    assert user_entry.Data.LastStatus == "完成"


@pytest.mark.asyncio
async def test_worker_does_not_retry_permanent_failures(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    user_entry = scripts[sid].users[user_id]
    node = _user_node(user_entry)
    worker = M7AWorker(expander, node, user_entry)
    worker.user_info = node
    worker.script_info = script_info
    worker.task_info = task_info

    calls: list = []

    async def fake_run_target(root_path, target, **kwargs):
        calls.append(1)
        return RunResult(success=False, returncode=3, message="三月七首次使用尚未确认")

    monkeypatch.setattr("m7a_adapter.tasks.worker.run_target", fake_run_target)
    monkeypatch.setattr(
        "m7a_adapter.tasks.worker.send_result", AsyncMock(return_value=None)
    )

    await worker.main_logic()
    assert len(calls) == 1
    assert node.status == "异常"
    assert "首次使用" in user_entry.Data.LastError


@pytest.mark.asyncio
async def test_worker_stop_marks_cancelled_without_retry(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    user_entry = scripts[sid].users[user_id]
    node = _user_node(user_entry)
    worker = M7AWorker(expander, node, user_entry)
    worker.user_info = node
    worker.script_info = script_info
    worker.task_info = task_info

    async def fake_run_target(root_path, target, **kwargs):
        return RunResult(success=False, returncode=6, stopped=True, message="已停止")

    monkeypatch.setattr("m7a_adapter.tasks.worker.run_target", fake_run_target)
    monkeypatch.setattr(
        "m7a_adapter.tasks.worker.send_result", AsyncMock(return_value=None)
    )
    await worker.main_logic()
    assert node.status == "已取消"


@pytest.mark.asyncio
async def test_worker_workflow_target_has_no_account(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    user_entry = scripts[sid].users[user_id]
    user_entry.Info.TargetKind = "Workflow"
    user_entry.Info.Workflow = "每日"
    user_entry.Info.Account = "all"
    await user_entry.commit()
    assert user_entry.Info.TargetKind == "Workflow"
    assert user_entry.Info.Workflow == "每日"
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    node = _user_node(user_entry)
    worker = M7AWorker(expander, node, user_entry)
    worker.user_info = node
    worker.script_info = script_info
    worker.task_info = task_info

    seen: list = []

    async def fake_run_target(root_path, target, **kwargs):
        seen.append(target)
        return RunResult(success=True, returncode=0, run_id="r", status="success")

    monkeypatch.setattr("m7a_adapter.tasks.worker.run_target", fake_run_target)
    monkeypatch.setattr(
        "m7a_adapter.tasks.worker.send_result", AsyncMock(return_value=None)
    )
    await worker.main_logic()
    assert seen[0].kind == "Workflow"
    assert seen[0].workflow == "每日"
    assert "--account" not in seen[0].cli_args()


@pytest.mark.asyncio
async def test_prepare_skips_when_upstream_busy(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)

    from m7a_adapter.tasks import expander as expander_module

    class _Lock:
        def __enter__(self):
            return None

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(
        expander_module.script_install, "installation_access", lambda _root: _Lock()
    )
    monkeypatch.setattr(
        expander_module, "recover_pending", AsyncMock(return_value=False)
    )

    async def busy_status(_root):
        snapshot = UpstreamStatus()
        snapshot.active_run = {"run_id": "other"}
        return snapshot

    monkeypatch.setattr(expander_module.probe, "status_fresh", busy_status)
    skip = await expander.check()
    assert getattr(skip, "reason", "") and "已有任务在运行" in skip.reason


@pytest.mark.asyncio
async def test_prepare_requires_first_run_confirmation(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)

    from m7a_adapter.tasks import expander as expander_module

    class _Lock:
        def __enter__(self):
            return None

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(
        expander_module.script_install, "installation_access", lambda _root: _Lock()
    )
    monkeypatch.setattr(
        expander_module, "recover_pending", AsyncMock(return_value=False)
    )

    async def unconfirmed(_root):
        snapshot = UpstreamStatus()
        snapshot.first_run_completed = False
        return snapshot

    monkeypatch.setattr(expander_module.probe, "status_fresh", unconfirmed)
    reason = await expander.check()
    assert isinstance(reason, str) and "首次使用" in reason


@pytest.mark.asyncio
async def test_expander_stop_request_sets_event(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    assert expander.stop_event.is_set() is False
    expander.on_stop_requested()
    assert expander.stop_event.is_set() is True


@pytest.mark.asyncio
async def test_finish_result_persists_data_through_reload(
    isolated_app_paths, monkeypatch, tmp_path
):
    """Data 字段必须落盘：从配置存储重新读取也要能看到最近结果。"""

    from app.config import config_manager

    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    user_entry = scripts[sid].users[user_id]
    node = _user_node(user_entry)
    worker = M7AWorker(expander, node, user_entry)
    worker.user_info = node
    worker.script_info = script_info
    worker.task_info = task_info

    async def ok_run(root_path, target, **kwargs):
        return RunResult(success=True, returncode=0, run_id="run-9", status="success")

    monkeypatch.setattr("m7a_adapter.tasks.worker.run_target", ok_run)
    monkeypatch.setattr(
        "m7a_adapter.tasks.worker.send_result", AsyncMock(return_value=None)
    )
    await worker.main_logic()

    await script_info.commit()
    stored = config_manager.get_collection("ScriptConfig")
    reloaded = stored[sid].users[user_id]
    assert reloaded.Data.LastRunId == "run-9"
    assert reloaded.Data.LastStatus == "完成"
    assert reloaded.Data.LastFinishedAt


@pytest.mark.asyncio
async def test_stop_during_retry_backoff_is_recorded_cancelled(
    isolated_app_paths, monkeypatch, tmp_path
):
    """第一次尝试失败后等待重试时用户停止：记「已取消」，不记任务失败。"""

    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    user_entry = scripts[sid].users[user_id]
    node = _user_node(user_entry)
    worker = M7AWorker(expander, node, user_entry)
    worker.user_info = node
    worker.script_info = script_info
    worker.task_info = task_info

    async def failing_run(root_path, target, **kwargs):
        return RunResult(
            success=False, returncode=1, run_id="run-stopped", message="执行失败"
        )

    async def stop_now(_seconds):
        expander.on_stop_requested()
        return True

    send_result = AsyncMock(return_value=None)
    monkeypatch.setattr("m7a_adapter.tasks.worker.run_target", failing_run)
    monkeypatch.setattr("m7a_adapter.tasks.worker.send_result", send_result)
    worker._sleep_or_stop = stop_now
    await worker.main_logic()
    assert node.status == "已取消"
    assert user_entry.Data.LastStatus == "已取消"
    # 已跑过上游：运行编号要写回，不能保留上一次运行的编号。
    assert user_entry.Data.LastRunId == "run-stopped"
    # 与 _finish_result 的取消路径一致：通知按「已取消」发出。
    send_result.assert_awaited_once()
    notified = send_result.await_args.kwargs["result"]
    assert notified.stopped is True and notified.success is False


@pytest.mark.asyncio
async def test_stop_before_first_attempt_does_not_send_result(
    isolated_app_paths, monkeypatch, tmp_path
):
    """还没开始任何尝试就停止：没有运行结果可通知，也不改写遗留的运行编号。"""

    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    user_entry = scripts[sid].users[user_id]
    user_entry.Data.LastRunId = "run-previous"
    node = _user_node(user_entry)
    worker = M7AWorker(expander, node, user_entry)
    worker.user_info = node
    worker.script_info = script_info
    worker.task_info = task_info

    async def never_run(root_path, target, **kwargs):
        raise AssertionError("不应启动上游")

    send_result = AsyncMock(return_value=None)
    monkeypatch.setattr("m7a_adapter.tasks.worker.run_target", never_run)
    monkeypatch.setattr("m7a_adapter.tasks.worker.send_result", send_result)
    expander.on_stop_requested()

    await worker.main_logic()
    assert node.status == "已取消"
    assert user_entry.Data.LastRunId == "run-previous"
    send_result.assert_not_awaited()


@pytest.mark.asyncio
async def test_log_window_is_bounded(isolated_app_paths, monkeypatch, tmp_path):
    """长任务输出必须走滚动窗口，不能无限增长调度台日志字符串。"""

    from m7a_adapter.tasks.worker import LOG_WINDOW_LINES

    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    user_entry = scripts[sid].users[user_id]
    worker = M7AWorker(expander, _user_node(user_entry), user_entry)
    worker.script_info = script_info

    for index in range(LOG_WINDOW_LINES * 3):
        await worker._output_line(f"第 {index} 行")
    await worker._flush_log()
    assert len(worker._window) == LOG_WINDOW_LINES
    assert script_info.log.count("\n") == LOG_WINDOW_LINES - 1
    assert script_info.log.endswith(f"第 {LOG_WINDOW_LINES * 3 - 1} 行")


@pytest.mark.asyncio
async def test_auto_update_blocking_outcome_stops_task(
    isolated_app_paths, monkeypatch, tmp_path
):
    """回滚也失败时（blocking=True），必须阻止任务启动，而不是在半更新的目录上继续跑。"""

    from m7a_adapter.installation.update import UpdateOutcome

    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    expander._auto_update_done = False

    from m7a_adapter.tasks import expander as expander_module

    seen: dict = {}

    async def fake_update(root_path, **kwargs):
        seen.update(kwargs)
        seen["root"] = root_path
        return UpdateOutcome(
            checked=True,
            updated=False,
            blocking=True,
            message="更新失败且回滚未完成",
        )

    monkeypatch.setattr(expander_module, "install_update", fake_update)
    monkeypatch.setattr(
        expander_module, "Config", SimpleNamespace(proxy=None), raising=False
    )
    with pytest.raises(RuntimeError, match="回滚未完成"):
        await expander._auto_update_if_needed(root)
    # 三个入口都要带上宿主代理与取消检查，不能绕开宿主设置。
    assert seen["proxy"] is None
    assert callable(seen["should_abort"])


@pytest.mark.asyncio
async def test_auto_update_non_blocking_failure_keeps_running(
    isolated_app_paths, monkeypatch, tmp_path
):
    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    expander._auto_update_done = False

    from m7a_adapter.installation.update import UpdateOutcome
    from m7a_adapter.tasks import expander as expander_module

    async def fake_update(root_path, **kwargs):
        return UpdateOutcome(checked=True, updated=False, message="已是最新版本")

    monkeypatch.setattr(expander_module, "install_update", fake_update)
    monkeypatch.setattr(
        expander_module, "Config", SimpleNamespace(proxy=None), raising=False
    )
    await expander._auto_update_if_needed(root)
    assert expander.script_config.Info.InstalledVersion == "2026.12.10"


@pytest.mark.asyncio
async def test_auto_update_unknown_download_state_stops_task(
    isolated_app_paths, monkeypatch, tmp_path
):
    """FluxdownCancelUnconfirmed 表示后台写入权未知，不能吞掉后照常运行。"""

    from auto_mas_core.host.utils_common_fluxdown_cli import FluxdownCancelUnconfirmed

    root = _install_root(tmp_path)
    scripts, sid, user_id = await _collections(monkeypatch, root)
    expander, script_info, task_info = _expander(monkeypatch, scripts, sid, root)
    expander._auto_update_done = False

    from m7a_adapter.tasks import expander as expander_module

    async def fake_update(root_path, **kwargs):
        raise FluxdownCancelUnconfirmed("后台仍在写")

    monkeypatch.setattr(expander_module, "install_update", fake_update)
    monkeypatch.setattr(
        expander_module, "Config", SimpleNamespace(proxy=None), raising=False
    )
    with pytest.raises(RuntimeError, match="状态无法确认"):
        await expander._auto_update_if_needed(root)
