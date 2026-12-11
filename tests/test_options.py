"""声明式下拉数据源：无路径时降级、有路径时返回上游列表。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from m7a_adapter import api
from m7a_adapter.cli.probe import AccountItem, OptionItem, UpstreamStatus


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(api.router)
    return app


async def _get(app: FastAPI, path: str, params: dict | None = None) -> dict:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(path, params=params or {})
    assert response.status_code == 200
    return response.json()


@pytest.mark.asyncio
async def test_all_options_degrade_to_empty_without_path() -> None:
    app = _app()
    for path in ("/options/tasks", "/options/workflows", "/options/accounts"):
        payload = await _get(app, f"/api/plugin/m7a_adapter{path}")
        assert payload["code"] == 200 and payload["status"] == "success"
    accounts = await _get(app, "/api/plugin/m7a_adapter/options/accounts")
    assert accounts["data"] == [{"value": "", "label": "当前登录账号"}]


@pytest.mark.asyncio
async def test_options_reject_path_without_agent_cli(tmp_path: Path) -> None:
    app = _app()
    payload = await _get(
        app, "/api/plugin/m7a_adapter/options/tasks", {"path": str(tmp_path)}
    )
    assert payload["data"] == []


@pytest.mark.asyncio
async def test_tasks_and_workflows_map_upstream_lists(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "m7a"
    root.mkdir()
    (root / "m7a.exe").write_text("x", encoding="utf-8")

    async def fake_tasks(_root):
        return [OptionItem("main", "完整运行"), OptionItem("routine", "日常")]

    async def fake_workflows(_root):
        return [OptionItem("每日", "每日")]

    monkeypatch.setattr(api.probe, "tasks", fake_tasks)
    monkeypatch.setattr(api.probe, "workflows", fake_workflows)
    app = _app()
    params = {"path": str(root)}
    tasks = await _get(app, "/api/plugin/m7a_adapter/options/tasks", params)
    workflows = await _get(app, "/api/plugin/m7a_adapter/options/workflows", params)
    assert tasks["data"] == [
        {"value": "main", "label": "完整运行"},
        {"value": "routine", "label": "日常"},
    ]
    assert workflows["data"] == [{"value": "每日", "label": "每日"}]


@pytest.mark.asyncio
async def test_account_options_include_rotation_and_issues(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "m7a"
    root.mkdir()
    (root / "m7a.exe").write_text("x", encoding="utf-8")

    class _Snapshot(UpstreamStatus):
        def account_items(self):
            return [
                AccountItem("1001", "甲"),
                AccountItem("1002", "乙", issue="stale"),
            ]

    async def fake_status(_root):
        return _Snapshot(accounts={"effective": True})

    monkeypatch.setattr(api.probe, "status", fake_status)
    app = _app()
    payload = await _get(
        app, "/api/plugin/m7a_adapter/options/accounts", {"path": str(root)}
    )
    values = [item["value"] for item in payload["data"]]
    assert values == ["", "all", "1001", "1002"]
    assert "待处理" in payload["data"][3]["label"]


@pytest.mark.asyncio
async def test_probe_errors_never_become_500(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "m7a"
    root.mkdir()
    (root / "m7a.exe").write_text("x", encoding="utf-8")

    async def boom(_root):
        raise RuntimeError("boom")

    monkeypatch.setattr(api.probe, "tasks", boom)
    monkeypatch.setattr(api.probe, "account_options", boom)
    app = _app()
    tasks = await _get(
        app, "/api/plugin/m7a_adapter/options/tasks", {"path": str(root)}
    )
    accounts = await _get(
        app, "/api/plugin/m7a_adapter/options/accounts", {"path": str(root)}
    )
    assert tasks["data"] == []
    assert accounts["data"] == [{"value": "", "label": "当前登录账号"}]


@pytest.mark.asyncio
async def test_installation_discover_lists_only_valid_installs(
    tmp_path: Path, monkeypatch
) -> None:
    valid = tmp_path / "m7a"
    valid.mkdir()
    (valid / "m7a.exe").write_bytes(b"stub")
    broken = tmp_path / "broken"
    broken.mkdir()

    monkeypatch.setattr(
        api,
        "load_installs",
        lambda: [
            SimpleNamespace(path=valid, label="有效安装", version="2026.12.10"),
            SimpleNamespace(path=broken, label="损坏安装", version=""),
        ],
    )
    app = _app()
    payload = await _get(app, "/api/plugin/m7a_adapter/installation/discover")
    assert payload["data"] == [
        {"value": str(valid), "label": "有效安装", "version": "2026.12.10"}
    ]
