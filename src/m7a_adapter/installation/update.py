"""三月七安装与更新编排：查、下、校验、事务安装、回滚。

对外只有三个入口：
- :func:`check_update` 只查版本，不联网下载、不写安装目录；
- :func:`install_update` 查完就装，可预期失败收敛为 ``UpdateOutcome``；
- :func:`recover_pending` 在运行前回滚上一轮崩在中途的安装。

调用方负责安装目录锁（``script_install.installation_access``）与用户可见日志。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import httpx
from auto_mas_core.host.core_script_update import script_downloader
from auto_mas_core.host.utils import format_exception_reason, get_logger

from .apply import (
    ApplyResult,
    M7AUpdateApplyError,
    apply_package,
    has_pending_journal,
    rollback,
    work_dir,
)
from .discover import (
    DiscoveryResult,
    UpdateCandidate,
    UpdateDiscoveryError,
    authorize_mirror_download,
    discover,
)
from .download import AbortFn, M7AUpdateAborted
from .guards import (
    check_disk_space,
    check_no_process_running,
    check_writable,
    expanded_size_of_zip,
)
from .paths import agent_cli, game_cli, launcher, read_version, same_version
from .spec import MIRRORCHYAN_RID, SOURCES, SourceId
from .worker import run_install_worker

logger = get_logger("三月七更新")

LogFn = Callable[[str], None]

LABEL = "三月七"


@dataclass(frozen=True)
class UpdateOutcome:
    """一次更新尝试的结果。"""

    checked: bool
    updated: bool
    current_version: str | None = None
    latest_version: str | None = None
    update_available: bool = False
    message: str = ""
    #: 目录可能处于中间状态——调用方应让本轮任务进入异常态，别继续跑。
    blocking: bool = False

    @property
    def installable(self) -> bool:
        return self.updated or not self.blocking


def _noop(_: str) -> None:
    return None


def find_seven_zip(root: Path) -> Path | None:
    """三月七安装目录自带的 7z 解包器（它官方更新器用的同一个二进制）。

    只在自己的目录里找，不额外引入 7z 依赖；找不到就退回完整 zip。
    """

    candidate = root / "assets" / "binary" / "7za.exe"
    return candidate if candidate.is_file() else None


def coerce_source(source: str) -> SourceId:
    """把配置里的源收敛到支持集合；非法值回到默认 GitHub，并留日志。"""

    value = str(source or "").strip()
    if value in SOURCES:
        return value  # type: ignore[return-value]
    logger.warning(f"三月七更新：不支持下载源 {value!r}，回退到 {SOURCES[0]}")
    return SOURCES[0]


async def check_update(
    install_root: Path,
    *,
    source: str,
    channel: str = "stable",
    cdk: str = "",
    proxy: httpx.Proxy | None = None,
) -> DiscoveryResult:
    """只查版本；即将下载时才由调用方再次要求 Mirror 酱授权。"""

    current = await asyncio.to_thread(read_version, install_root)
    return await discover(
        current_version=current,
        source=coerce_source(source),
        channel=channel,
        cdk=cdk,
        proxy=proxy,
        seven_zip_available=find_seven_zip(install_root) is not None,
    )


def cache_package_path(
    download_dir: Path, candidate: UpdateCandidate, proxy: httpx.Proxy | None
) -> Path:
    """按来源 URL 与下载方式隔离半包，防止跨源/跨下载器复用或双写。"""

    version = (
        re.sub(r"[^A-Za-z0-9._-]", "_", candidate.latest_version)[:48] or "unknown"
    )
    downloader = script_downloader(candidate.source)
    if proxy is not None and proxy.auth is not None:
        downloader = "builtin"
    identity = "\0".join(
        (candidate.source, candidate.download_url, downloader, candidate.asset_kind)
    )
    stamp = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    suffix = ".7z" if candidate.asset_kind == "7z" else ".zip"
    return download_dir / f"{MIRRORCHYAN_RID}-{version}-{downloader}-{stamp}{suffix}"


async def install_update(
    install_root: Path,
    *,
    source: str,
    channel: str = "stable",
    cdk: str = "",
    proxy: httpx.Proxy | None = None,
    download_dir: Path,
    send_log: LogFn | None = None,
    should_abort: AbortFn | None = None,
) -> UpdateOutcome:
    """查、下、装。任何可预期失败都收敛成 ``UpdateOutcome``，不向上抛。

    ``should_abort`` 由调用方在取消时置位（例如用户再点一次「更新」或停用
    插件）：检查与下载都会尽快退出；一旦进入安装事务则等写入结束再交还取消。

    安装和回滚一旦开始会等待写入完成，再交还取消，避免目录锁先释放而后台
    仍在改文件。
    """

    log = send_log or _noop
    if not install_root.is_dir():
        return UpdateOutcome(checked=False, updated=False, message="安装目录不存在")

    try:
        result = await check_update(
            install_root, source=source, channel=channel, cdk=cdk, proxy=proxy
        )
    except UpdateDiscoveryError as exc:
        log(f"{LABEL}更新检查失败：{exc}")
        return UpdateOutcome(checked=False, updated=False, message=str(exc))
    except Exception as exc:  # noqa: BLE001 - 检查失败绝不能拖垮任务
        logger.opt(exception=True).warning("三月七更新：检查更新时出错")
        return UpdateOutcome(
            checked=False,
            updated=False,
            message=format_exception_reason(exc, stage="检查三月七更新失败"),
        )

    base = {
        "checked": True,
        "current_version": result.current_version,
        "latest_version": result.latest_version,
        "update_available": result.update_available,
    }

    if result.blocked_reason:
        if result.update_available:
            log(
                f"{LABEL}有新版本 {result.latest_version}，但无法安装："
                f"{result.blocked_reason}"
            )
        else:
            log(f"{LABEL}跳过更新：{result.blocked_reason}")
        return UpdateOutcome(**base, updated=False, message=result.blocked_reason)

    if not result.update_available:
        log(f"{LABEL}已是最新版本（{result.current_version or '未知'}）")
        return UpdateOutcome(**base, updated=False)

    # ── 前置门：任一不过就跳过本轮，目录一动不动 ──
    for check in (check_no_process_running, check_writable):
        failure = await asyncio.to_thread(check, install_root)
        if failure:
            log(f"{LABEL}跳过更新：{failure.reason}")
            return UpdateOutcome(**base, updated=False, message=failure.reason)

    if should_abort and should_abort():
        raise asyncio.CancelledError
    if result.download_authorization_pending:
        try:
            result = await authorize_mirror_download(
                result, channel=channel, cdk=cdk, proxy=proxy
            )
        except Exception as exc:  # noqa: BLE001 - 授权失败不阻止使用现有版本
            message = format_exception_reason(exc, stage="获取 Mirror 酱下载授权失败")
            log(f"{LABEL}{message}")
            return UpdateOutcome(**base, updated=False, message=message)
        if result.blocked_reason:
            log(
                f"{LABEL}有新版本 {result.latest_version}，但无法安装："
                f"{result.blocked_reason}"
            )
            return UpdateOutcome(**base, updated=False, message=result.blocked_reason)

    candidate = result.candidate
    assert candidate is not None  # 进入实际下载时必须已有授权候选

    log(f"{LABEL}发现新版本 {candidate.latest_version}，开始下载")
    package = cache_package_path(download_dir, candidate, proxy)
    try:
        package = await _download_with_space_check(
            candidate,
            package,
            install_root=install_root,
            download_dir=download_dir,
            proxy=proxy,
            log=log,
            should_abort=should_abort,
        )
    except M7AUpdateAborted as exc:
        log(f"{LABEL}{exc}")
        return UpdateOutcome(**base, updated=False, message=str(exc))
    except UpdateDiscoveryError as exc:
        log(f"{LABEL}下载失败：{exc}")
        return UpdateOutcome(**base, updated=False, message=str(exc))
    if package is None:
        return UpdateOutcome(**base, updated=False, message="磁盘余量不足，已跳过更新")

    # 下载完才知道解压后的确切体积，装之前再核一次安装卷。
    if candidate.asset_kind == "zip":
        try:
            expanded = await run_install_worker(partial(expanded_size_of_zip, package))
        except Exception:  # noqa: BLE001 - 读不出就沿用粗估
            expanded = None
        if expanded is not None:
            failure = check_disk_space(
                install_root=install_root,
                download_dir=download_dir,
                package_bytes=0,
                expanded_bytes=expanded,
            )
            if failure:
                log(f"{LABEL}跳过更新：{failure.reason}")
                return UpdateOutcome(**base, updated=False, message=failure.reason)

    if should_abort and should_abort():
        raise asyncio.CancelledError
    log(f"{LABEL}下载完成，开始校验并安装更新")
    validation_cancelled = threading.Event()

    def apply_verified_package() -> ApplyResult:
        # 候选必须在最后一次异步读取之后复核；不能在此期间由上游自身更新器
        # 安装的新版本上再覆盖旧包。
        failure = check_no_process_running(install_root)
        if failure:
            raise UpdateDiscoveryError(failure.reason)
        if not same_version(read_version(install_root), candidate.current_version):
            raise UpdateDiscoveryError("下载期间安装版本已变化，请重新检查更新")
        if validation_cancelled.is_set() or (should_abort and should_abort()):
            raise asyncio.CancelledError
        return apply_package(
            package,
            install_root,
            from_version=candidate.current_version,
            to_version=candidate.latest_version,
            seven_zip=find_seven_zip(install_root),
        )

    try:
        applied = await run_install_worker(
            apply_verified_package, cancel_event=validation_cancelled
        )
    except M7AUpdateApplyError as exc:
        log(f"{LABEL}更新失败：{exc}")
        return UpdateOutcome(
            **base, updated=False, message=str(exc), blocking=not exc.rolled_back
        )
    except UpdateDiscoveryError as exc:
        log(f"{LABEL}更新失败，目录未改动：{exc}")
        return UpdateOutcome(**base, updated=False, message=str(exc))
    finally:
        _discard(package)

    if not agent_cli(install_root).is_file():
        message = "更新完成，但安装目录缺少 m7a.exe，请安装当前版本的三月七"
        log(message)
        return UpdateOutcome(
            **{**base, "current_version": applied.to_version},
            updated=True,
            message=message,
            blocking=True,
        )

    message = f"{LABEL}已更新到 {applied.to_version}（{applied.changed_files} 个文件）"
    log(message)
    logger.success(f"三月七更新：{message}")
    return UpdateOutcome(
        **{**base, "current_version": applied.to_version},
        updated=True,
        message=message,
    )


async def install_fresh(
    install_root: Path,
    *,
    source: str,
    channel: str = "stable",
    cdk: str = "",
    proxy: httpx.Proxy | None = None,
    download_dir: Path,
    send_log: LogFn | None = None,
) -> UpdateOutcome:
    """在空目录安装一份完整三月七；目录非空或已有入口时拒绝。"""

    install_root.mkdir(parents=True, exist_ok=True)
    if agent_cli(install_root).is_file() or game_cli(install_root).is_file():
        return await install_update(
            install_root,
            source=source,
            channel=channel,
            cdk=cdk,
            proxy=proxy,
            download_dir=download_dir,
            send_log=send_log,
        )
    log = send_log or _noop
    # 上一次首次安装崩在中途时，目录里只剩 .automas_update/（stage/backup/
    # journal）与少量残片，既不像三月七安装也不是空目录。先回滚，让目录回到
    # 「空」再走下面的门；否则安装按钮会永久拒绝这个目录。
    if has_pending_journal(install_root):
        # 与 recover_pending 同一道门：有进程正跑在该目录里时回滚会与它抢文件，
        # 宁可保留现场、让用户先关掉三月七，也不冒险改写。
        running = await asyncio.to_thread(check_no_process_running, install_root)
        if running:
            message = f"发现未完成的安装，但{running.reason}"
            log(message)
            return UpdateOutcome(checked=False, updated=False, message=message)
        try:
            recovered = await run_install_worker(partial(rollback, install_root))
        except Exception as exc:  # noqa: BLE001 - 回滚失败时保留现场并拒绝继续
            message = f"发现未完成的安装但回滚失败：{exc}；请检查 {install_root}"
            log(message)
            return UpdateOutcome(checked=False, updated=False, message=message)
        if not recovered:
            message = (
                f"{install_root} 有无法识别的未完成安装记录，"
                "为保住备份已拒绝继续；请手动检查后重试"
            )
            log(message)
            return UpdateOutcome(checked=False, updated=False, message=message)
    # 只在空目录或已识别为三月七安装（缺 CLI 的旧版）里装；避免往用户
    # 选错的文件夹（例如别的软件目录）里写入几百 MB。`.automas_update/` 是
    # 本插件自己的临时目录（崩在写 journal 之前只剩 stage/backup 残片），
    # 不算「用户内容」；apply_package 会在解包前重置它。
    staging = work_dir(install_root)
    if any(entry != staging for entry in install_root.iterdir()) and not (
        launcher(install_root).is_file()
        or read_version(install_root)
        or (install_root / "assets" / "config" / "version.txt").is_file()
    ):
        message = (
            f"{install_root} 既不是空目录，也不像三月七安装目录；"
            "请选择一个空文件夹或已有三月七的目录"
        )
        log(message)
        return UpdateOutcome(checked=False, updated=False, message=message)
    for check in (check_no_process_running, check_writable):
        failure = await asyncio.to_thread(check, install_root)
        if failure:
            log(f"{LABEL}无法安装：{failure.reason}")
            return UpdateOutcome(checked=False, updated=False, message=failure.reason)
    try:
        result = await check_update(
            install_root, source=source, channel=channel, cdk=cdk, proxy=proxy
        )
    except Exception as exc:  # noqa: BLE001
        return UpdateOutcome(
            checked=False,
            updated=False,
            message=format_exception_reason(exc, stage="检查三月七版本失败"),
        )
    if result.latest_version is None:
        return UpdateOutcome(
            checked=False,
            updated=False,
            message=result.blocked_reason or "没有查到可安装的三月七版本",
        )
    if result.blocked_reason and source == "MirrorChyan":
        return UpdateOutcome(
            checked=True,
            updated=False,
            latest_version=result.latest_version,
            update_available=True,
            message=result.blocked_reason,
        )
    if result.candidate is None and source == "MirrorChyan":
        # 首次安装没有本地版本，discover 会认为「有新版」；需要授权后才有候选。
        authorized = await authorize_mirror_download(
            result, channel=channel, cdk=cdk.strip(), proxy=proxy
        )
        if authorized.blocked_reason or authorized.candidate is None:
            return UpdateOutcome(
                checked=True,
                updated=False,
                latest_version=result.latest_version,
                update_available=True,
                message=authorized.blocked_reason or "未取得下载地址",
            )
        result = authorized
    if result.candidate is None:
        return UpdateOutcome(
            checked=True,
            updated=False,
            latest_version=result.latest_version,
            update_available=False,
            message=result.blocked_reason or "未取得可安装的更新包",
        )
    # 空目录没有版本标记，apply_package 的版本校验需要目标版本；
    # 直接复用事务逻辑，但以候选版本为准。
    candidate = result.candidate
    package = cache_package_path(download_dir, candidate, proxy)
    log(f"{LABEL}开始安装版本 {candidate.latest_version}")
    package = await _download_with_space_check(
        candidate,
        package,
        install_root=install_root,
        download_dir=download_dir,
        proxy=proxy,
        log=log,
    )
    if package is None:
        return UpdateOutcome(
            checked=True,
            updated=False,
            latest_version=candidate.latest_version,
            update_available=True,
            message="磁盘余量不足",
        )
    try:
        applied = await run_install_worker(
            partial(
                apply_package,
                package,
                install_root,
                from_version=None,
                to_version=candidate.latest_version,
                seven_zip=find_seven_zip(install_root),
            )
        )
    except M7AUpdateApplyError as exc:
        return UpdateOutcome(
            checked=True,
            updated=False,
            latest_version=candidate.latest_version,
            update_available=True,
            message=str(exc),
            blocking=not exc.rolled_back,
        )
    except UpdateDiscoveryError as exc:
        return UpdateOutcome(
            checked=True,
            updated=False,
            latest_version=candidate.latest_version,
            update_available=True,
            message=str(exc),
        )
    finally:
        _discard(package)
    if not agent_cli(install_root).is_file():
        return UpdateOutcome(
            checked=True,
            updated=True,
            current_version=applied.to_version,
            latest_version=candidate.latest_version,
            message="安装完成，但缺少 m7a.exe；请确认下载的是当前版本的完整包",
            blocking=True,
        )
    message = (
        f"{LABEL}已安装版本 {applied.to_version}（{applied.changed_files} 个文件）"
    )
    log(message)
    return UpdateOutcome(
        checked=True,
        updated=True,
        current_version=applied.to_version,
        latest_version=candidate.latest_version,
        message=message,
    )


async def recover_pending(install_root: Path, *, send_log: LogFn | None = None) -> bool:
    """回滚上一轮崩在中途的更新。在运行前调用，不联网。"""

    log = send_log or _noop
    if not install_root.is_dir() or not has_pending_journal(install_root):
        return False
    failure = await asyncio.to_thread(check_no_process_running, install_root)
    if failure:
        raise UpdateDiscoveryError(f"存在未完成更新，当前无法回滚：{failure.reason}")
    try:
        done = await run_install_worker(partial(rollback, install_root))
    except Exception as exc:  # noqa: BLE001
        logger.opt(exception=True).error(f"三月七更新：回滚 {install_root} 失败")
        log(f"发现未完成的更新但回滚失败：{exc}")
        raise UpdateDiscoveryError("未完成更新无法回滚，已阻止任务启动") from exc
    if not done:
        raise UpdateDiscoveryError("未完成更新记录无法恢复，已阻止任务启动")
    log(f"已回滚上一次未完成的更新：{install_root}")
    return done


async def _download_with_space_check(
    candidate: UpdateCandidate,
    package: Path,
    *,
    install_root: Path,
    download_dir: Path,
    proxy: httpx.Proxy | None,
    log: LogFn,
    should_abort: AbortFn | None = None,
) -> Path | None:
    from .download import download_package

    # Mirror 酱给的是一次性直链，HEAD 预检也算一次消费，会把真正的下载打空。
    # 其余源可以先问一下体积，好在动手前就把磁盘不足挡掉。
    if candidate.source != "MirrorChyan":
        size = await _remote_size(candidate.download_url, proxy=proxy)
        if size:
            failure = check_disk_space(
                install_root=install_root,
                download_dir=download_dir,
                package_bytes=size,
            )
            if failure:
                log(f"跳过更新：{failure.reason}")
                return None

    last_report = 0.0

    def progress(downloaded: int, total: int) -> None:
        nonlocal last_report
        now = time.monotonic()
        if now - last_report >= 1 or (total > 0 and downloaded >= total):
            amount = f"{downloaded / 1024**2:.1f} MB"
            if total > 0:
                amount = (
                    f"{downloaded * 100 / total:.1f}%"
                    f"（{amount} / {total / 1024**2:.1f} MB）"
                )
            log(f"{LABEL}更新下载：{amount}")
            last_report = now

    return await download_package(
        candidate, package, proxy=proxy, progress=progress, should_abort=should_abort
    )


async def _remote_size(url: str, *, proxy: httpx.Proxy | None) -> int:
    """取远端体积用于磁盘预检。取不到就返回 0，跳过粗估这一步。"""

    try:
        async with httpx.AsyncClient(
            proxy=proxy, follow_redirects=True, timeout=30.0
        ) as client:
            response = await client.head(url, headers={"User-Agent": "AutoMasGui"})
            if response.status_code >= 400:
                return 0
            return int(response.headers.get("Content-Length") or 0)
    except Exception:  # noqa: BLE001 - 预检失败不该阻止下载
        return 0


def _discard(package: Path) -> None:
    try:
        package.unlink()
    except OSError:
        pass


__all__ = [
    "UpdateOutcome",
    "check_update",
    "find_seven_zip",
    "install_fresh",
    "install_update",
    "recover_pending",
]
