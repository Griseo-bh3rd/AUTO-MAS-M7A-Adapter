"""版本发现：查最新版本并解析出下载地址。

Mirror 酱的免 CDK 接口是**版本权威**。下载源只决定字节从哪来，不参与版本判断，
也**绝不自动分流**：选了 Mirror 酱而 CDK 不可用时报错跳过，不悄悄换成 GitHub。

唯一的例外是「用户选了 GitHub 而 Mirror 酱不可达」：此时回退查 GitHub 自己的
release 接口。字节仍来自用户选定的源，所以不违反上面那条。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import httpx
from auto_mas_core.host.services_update_transport import (
    MirrorResourceError,
    request_mirror_resource,
)
from auto_mas_core.host.utils import (
    MIRROR_ERROR_INFO,
    format_exception_reason,
    get_logger,
)
from packaging.version import InvalidVersion, Version

from .spec import GITHUB_REPO, MIRRORCHYAN_RID, SourceId, select_asset_name

logger = get_logger("三月七更新发现")

_GITHUB_API = "https://api.github.com"
_USER_AGENT = "AutoMasGui"
_TIMEOUT = 30.0

#: 这些码表示 CDK 本身有问题，但版本号仍然可用——照常上报「有新版」，
#: 只是标注不可安装，让用户知道该去续 CDK 而不是以为没更新。
_CDK_ERROR_CODES = frozenset({7001, 7002, 7003, 7004, 7005})


class UpdateDiscoveryError(RuntimeError):
    """版本发现或下载准备阶段的可预期失败。"""


@dataclass(frozen=True)
class _LatestVersion:
    """保留版本信息与下载受阻原因，避免 CDK 错误在版本比较后丢失。"""

    version: str
    release_note: str = ""
    download_url: str = ""
    sha256: str = ""
    blocked_reason: str | None = None


@dataclass(frozen=True)
class UpdateCandidate:
    """一次可执行的更新。"""

    current_version: str | None
    latest_version: str
    source: SourceId
    asset_kind: str  # "7z" | "zip"
    download_url: str
    sha256: str = ""
    release_note: str = ""


@dataclass(frozen=True)
class DiscoveryResult:
    """版本发现的结论。``candidate`` 为空表示无需或无法更新。"""

    current_version: str | None
    latest_version: str | None
    update_available: bool
    candidate: UpdateCandidate | None = None
    #: 下载受阻原因（CDK 失效、源不给地址等），不因本地已是最新版而丢弃。
    blocked_reason: str | None = None
    download_authorization_pending: bool = False

    @property
    def installable(self) -> bool:
        return self.candidate is not None or self.download_authorization_pending

    @property
    def message(self) -> str:
        if self.blocked_reason:
            return self.blocked_reason
        if not self.update_available:
            return f"已是最新版本 {self.current_version or ''}".strip()
        if self.candidate is None:
            return f"发现新版本 {self.latest_version}，但当前不可安装"
        return f"发现新版本 {self.latest_version}"


def is_newer(remote: str, current: str | None) -> bool:
    """比较版本。解析不了时保守地当作「没有新版」，不乱升级。"""

    try:
        remote_version = Version(str(remote).lstrip("v"))
        if not current:
            return True
        return remote_version > Version(str(current).lstrip("v"))
    except InvalidVersion:
        logger.warning(
            f"三月七更新：无法解析版本 {remote!r} / {current!r}，跳过本次更新"
        )
        return False


async def discover(
    *,
    current_version: str | None,
    source: SourceId,
    channel: str = "stable",
    cdk: str = "",
    proxy: httpx.Proxy | None = None,
    seven_zip_available: bool = False,
    for_download: bool = False,
) -> DiscoveryResult:
    """查出是否有新版，以及能不能从用户选的源装上。"""

    latest = await _query_latest(
        current_version=current_version,
        source=source,
        channel=channel,
        cdk="",
        proxy=proxy,
    )

    if not is_newer(latest.version, current_version):
        return DiscoveryResult(
            current_version=current_version,
            latest_version=latest.version,
            update_available=False,
            blocked_reason=latest.blocked_reason,
        )

    base = {
        "current_version": current_version,
        "latest_version": latest.version,
        "update_available": True,
    }

    if latest.blocked_reason:
        return DiscoveryResult(**base, blocked_reason=latest.blocked_reason)

    kind, asset = select_asset_name(can_extract_7z=seven_zip_available)

    if source == "MirrorChyan":
        cdk = cdk.strip()
        if not cdk:
            return DiscoveryResult(**base, blocked_reason=_MISSING_MIRROR_DOWNLOAD)
        result = DiscoveryResult(**base, download_authorization_pending=True)
        if for_download:
            return await authorize_mirror_download(
                result, channel=channel, cdk=cdk, proxy=proxy
            )
        return result

    url, sha = await _github_asset(latest.version, asset, proxy=proxy)
    if not url:
        return DiscoveryResult(
            **base,
            blocked_reason=f"GitHub 发行版 {latest.version} 中未找到资产 {asset}",
        )
    return DiscoveryResult(
        **base,
        candidate=UpdateCandidate(
            current_version=current_version,
            latest_version=latest.version,
            source=source,
            asset_kind=kind,
            download_url=url,
            sha256=sha,
            release_note=latest.release_note,
        ),
    )


_MISSING_MIRROR_DOWNLOAD = (
    "已选择 Mirror 酱作为下载源，但未取得下载地址；请检查 CDK 是否填写且仍然有效"
)


async def authorize_mirror_download(
    result: DiscoveryResult,
    *,
    channel: str,
    cdk: str,
    proxy: httpx.Proxy | None,
) -> DiscoveryResult:
    """只为已查到且即将下载的新版签发一次性全量包地址。"""

    assert result.download_authorization_pending
    authorized = await _query_latest(
        current_version=result.current_version,
        source="MirrorChyan",
        channel=channel,
        cdk=cdk.strip(),
        proxy=proxy,
    )
    result = replace(result, download_authorization_pending=False)
    if authorized.blocked_reason:
        return replace(result, blocked_reason=authorized.blocked_reason)
    if authorized.version != result.latest_version:
        raise UpdateDiscoveryError("Mirror 酱最新版本已变化，请重新检查更新")
    if not authorized.download_url:
        return replace(result, blocked_reason=_MISSING_MIRROR_DOWNLOAD)
    return replace(
        result,
        candidate=UpdateCandidate(
            current_version=result.current_version,
            latest_version=authorized.version,
            source="MirrorChyan",
            asset_kind="zip",
            download_url=authorized.download_url,
            sha256=authorized.sha256,
            release_note=authorized.release_note,
        ),
    )


async def _query_latest(
    *,
    current_version: str | None,
    source: SourceId,
    channel: str,
    cdk: str,
    proxy: httpx.Proxy | None,
) -> _LatestVersion:
    """查询版本，按用户选择的源处理 CDK 错误和 GitHub 回退。"""

    try:
        return await _query_mirrorchyan(
            current_version=current_version,
            channel=channel,
            cdk=cdk if source == "MirrorChyan" else "",
            proxy=proxy,
        )
    except UpdateDiscoveryError:
        raise
    except Exception as exc:  # noqa: BLE001 - 网络层异常形态很多，统一降级
        if isinstance(exc, MirrorResourceError) and source != "GitHub":
            reason = MIRROR_ERROR_INFO.get(exc.code, MIRROR_ERROR_INFO[1])
            if exc.code in _CDK_ERROR_CODES:
                # CDK 失败响应可能仍带版本号，只查版本与允许下载分别判断。
                data = exc.data if isinstance(exc.data, dict) else {}
                version = str(data.get("version_name") or "").strip()
                if version:
                    return _LatestVersion(
                        version=version,
                        release_note=str(data.get("release_note") or ""),
                        blocked_reason=reason,
                    )
            else:
                reason += f"（Mirror 酱返回 {exc.code}）"
            raise UpdateDiscoveryError(reason) from exc
        reason = format_exception_reason(exc, stage="查询三月七最新版本失败")
        if source != "GitHub":
            raise UpdateDiscoveryError(reason) from exc
        logger.warning(
            f"三月七更新：Mirror 酱不可达（{reason}），"
            f"用户已选 GitHub 源，改查 GitHub release 接口"
        )
        version = await _github_latest_tag(channel=channel, proxy=proxy)
        return _LatestVersion(version=version)


async def _query_mirrorchyan(
    *,
    current_version: str | None,
    channel: str,
    cdk: str,
    proxy: httpx.Proxy | None,
) -> _LatestVersion:
    params: dict[str, str] = {"user_agent": _USER_AGENT, "channel": channel or "stable"}
    # 故意不带 current_version：带上后 Mirror 酱返回增量包（顶层多一个
    # changes.json，程序在 March7thAssistant_full/ 下且只含变动文件），安装
    # 逻辑按全量包处理，会把整个目录装成子目录或拒装。不带时返回的全量包与
    # GitHub 发布附件逐字节一致。是否有新版由本地比较版本号决定，不依赖此参数。
    if cdk:
        params["cdk"] = cdk
    # rid 是单平台：带 os/arch 会 404，实测确认，别加。

    payload = await request_mirror_resource(
        MIRRORCHYAN_RID,
        params=params,
        proxy=proxy,
        timeout=_TIMEOUT,
    )

    data = payload.get("data") or {}
    version = str(data.get("version_name") or "").strip()

    if not version:
        raise UpdateDiscoveryError("Mirror 酱未返回版本号")

    return _LatestVersion(
        version=version,
        release_note=str(data.get("release_note") or ""),
        download_url=str(data.get("url") or ""),
        sha256=str(data.get("sha256") or ""),
    )


async def _github_latest_tag(*, channel: str, proxy: httpx.Proxy | None) -> str:
    """Mirror 酱不可达时的兜底，只服务已选 GitHub 源的用户。"""

    async with httpx.AsyncClient(
        proxy=proxy, follow_redirects=True, timeout=_TIMEOUT
    ) as client:
        if channel == "beta":
            response = await client.get(
                f"{_GITHUB_API}/repos/{GITHUB_REPO}/releases",
                params={"per_page": "5"},
                headers=_github_headers(),
            )
            response.raise_for_status()
            releases = response.json() or []
            if not releases:
                raise UpdateDiscoveryError("三月七没有可用的 GitHub 发行版")
            return str(releases[0].get("tag_name") or "")
        response = await client.get(
            f"{_GITHUB_API}/repos/{GITHUB_REPO}/releases/latest",
            headers=_github_headers(),
        )
        response.raise_for_status()
        return str((response.json() or {}).get("tag_name") or "")


async def _github_asset(
    tag: str,
    asset_name: str,
    *,
    proxy: httpx.Proxy | None,
) -> tuple[str, str]:
    """按 tag 精确取资产直链与 sha256（GitHub 的 ``digest`` 字段）。"""

    async with httpx.AsyncClient(
        proxy=proxy, follow_redirects=True, timeout=_TIMEOUT
    ) as client:
        payload = None
        for candidate_tag in _tag_candidates(tag):
            response = await client.get(
                f"{_GITHUB_API}/repos/{GITHUB_REPO}/releases/tags/{candidate_tag}",
                headers=_github_headers(),
            )
            if response.status_code == 404:
                continue
            response.raise_for_status()
            payload = response.json()
            break

    if not payload:
        raise UpdateDiscoveryError(f"GitHub 上没有三月七的发行版 {tag}")

    for asset in payload.get("assets") or []:
        if str(asset.get("name")) != asset_name:
            continue
        digest = str(asset.get("digest") or "")
        return str(asset.get("browser_download_url") or ""), digest.rpartition(":")[2]
    return "", ""


def _tag_candidates(tag: str) -> tuple[str, ...]:
    stripped = tag.lstrip("v")
    return (tag, stripped) if tag != stripped else (tag, f"v{tag}")


def _github_headers() -> dict[str, str]:
    return {"User-Agent": _USER_AGENT, "Accept": "application/vnd.github+json"}


__all__ = [
    "DiscoveryResult",
    "UpdateDiscoveryError",
    "UpdateCandidate",
    "discover",
    "is_newer",
]
