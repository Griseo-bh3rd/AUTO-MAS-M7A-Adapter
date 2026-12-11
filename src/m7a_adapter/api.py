"""声明式下拉数据源：上游任务、流程、账号与已登记安装。

全部只读；路径无效或没有 m7a.exe 时返回空列表并记录日志，绝不抛 500。
"""

from __future__ import annotations

from pathlib import Path

from auto_mas_core.host.utils import get_logger
from fastapi import APIRouter, Request

from m7a_adapter.cli import probe
from m7a_adapter.installation.paths import agent_cli, load_installs

logger = get_logger("三月七接口")

router = APIRouter(prefix="/api/plugin/m7a_adapter", tags=["三月七"])

_CURRENT_ONLY = [{"value": "", "label": "当前登录账号"}]


def _ok(data: list[dict]) -> dict:
    return {"code": 200, "status": "success", "message": "ok", "data": data}


def _root(request: Request) -> Path | None:
    raw = str(request.query_params.get("path") or "").strip()
    if not raw:
        return None
    root = Path(raw)
    if not agent_cli(root).is_file():
        return None
    return root


@router.get("/options/tasks")
async def tasks_options(request: Request) -> dict:
    root = _root(request)
    if root is None:
        return _ok([])
    try:
        return _ok(
            [
                {"value": item.value, "label": item.label}
                for item in await probe.tasks(root)
            ]
        )
    except Exception as error:  # noqa: BLE001 - 下拉失败降级为空
        logger.warning(f"读取三月七任务列表失败：{error}")
        return _ok([])


@router.get("/options/workflows")
async def workflows_options(request: Request) -> dict:
    root = _root(request)
    if root is None:
        return _ok([])
    try:
        return _ok(
            [
                {"value": item.value, "label": item.label}
                for item in await probe.workflows(root)
            ]
        )
    except Exception as error:  # noqa: BLE001
        logger.warning(f"读取三月七流程列表失败：{error}")
        return _ok([])


@router.get("/options/accounts")
async def accounts_options(request: Request) -> dict:
    root = _root(request)
    if root is None:
        return _ok(_CURRENT_ONLY)
    try:
        return _ok(
            [
                {"value": item.value, "label": item.label}
                for item in await probe.account_options(root)
            ]
        )
    except Exception as error:  # noqa: BLE001
        logger.warning(f"读取三月七账号列表失败：{error}")
        return _ok(_CURRENT_ONLY)


@router.get("/installation/discover")
async def installation_discover() -> dict:
    """已登记安装，按最近使用排序；供「查找安装」触发器选择。"""

    items = []
    for entry in load_installs():
        if not agent_cli(entry.path).is_file():
            continue
        items.append(
            {
                "value": str(entry.path),
                "label": entry.label,
                "version": entry.version,
            }
        )
    return _ok(items)
