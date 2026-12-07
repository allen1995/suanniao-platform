"""Thin wrapper around ``douyin-open-cli`` for auth, video listing, and snapshot storage.

Aligned with ``docs/重构方案-蒜鸟自媒体平台-v3-20261207.md`` (§0.5 & §6 M7) and
the ``douyin-open-cli`` skill contract.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from easel.timeouts import TIMEOUT_MODEL_TOOL_PROBE

DEFAULT_CLI_TIMEOUT = float(TIMEOUT_MODEL_TOOL_PROBE)
DEFAULT_COUNT = 20
MAX_COUNT = 30
DEFAULT_MAX_PAGES = 10
REQUIRED_VIDEO_LIST_SCOPE = "user.video.list.info"

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKS_DIR = REPO_ROOT / "outputs" / "_data" / "works" / "douyin"

AUTH_ERROR_CODES = frozenset({"auth_required", "auth_expired"})


class DouyinCLIError(Exception):
    """Structured error raised when ``douyin-open-cli`` fails or rejects a request."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        cli_error_code: str | None = None,
        log_id: str | None = None,
        missing_scopes: list[str] | None = None,
        reauthorization_required: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.cli_error_code = cli_error_code
        self.log_id = log_id
        self.missing_scopes = list(missing_scopes or [])
        self.reauthorization_required = reauthorization_required
        self.details = dict(details or {})

    @property
    def is_auth_error(self) -> bool:
        """Return True when the failure requires re-login or token refresh."""
        return self.code in AUTH_ERROR_CODES

    @property
    def is_scope_error(self) -> bool:
        """Return True when the failure is caused by missing OAuth scope."""
        return self.code == "missing_scope"

    def to_dict(self) -> dict[str, Any]:
        """Serialize error details into a JSON-safe dictionary."""
        return {
            "code": self.code,
            "message": self.message,
            "cli_error_code": self.cli_error_code,
            "log_id": self.log_id,
            "missing_scopes": list(self.missing_scopes),
            "reauthorization_required": self.reauthorization_required,
            "details": dict(self.details),
        }


def resolve_douyin_cli(cli_path: str | Path | None = None) -> str:
    """Locate the ``douyin-open-cli`` executable path.

    Resolution order: explicit argument -> ``DOUYIN_OPEN_CLI_BIN`` env var ->
    ``PATH`` lookup -> default Windows installer location under ``LOCALAPPDATA``.
    """
    candidates: list[Path] = []
    if cli_path is not None:
        raw = str(cli_path).strip()
        if not raw:
            raise DouyinCLIError("cli_not_installed", "douyin-open-cli 可执行路径为空")
        candidate = Path(raw)
        if candidate.is_file():
            return str(candidate)
        found = shutil.which(raw)
        if found:
            return found
        raise DouyinCLIError(
            "cli_not_installed",
            f"未找到指定的 douyin-open-cli 可执行文件：{raw}",
            details={"cli_path": raw},
        )

    env_bin = os.environ.get("DOUYIN_OPEN_CLI_BIN", "").strip()
    if env_bin:
        candidates.append(Path(env_bin))

    which_bin = shutil.which("douyin-open-cli")
    if which_bin:
        return which_bin

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        candidates.append(base / "douyin-open-cli" / "bin" / "douyin-open-cli.exe")

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    raise DouyinCLIError(
        "cli_not_installed",
        "未检测到 douyin-open-cli，请先安装并加入 PATH 或设置 DOUYIN_OPEN_CLI_BIN",
    )


def _build_env(auth_dir: str | Path | None = None) -> dict[str, str] | None:
    if auth_dir is None:
        return None
    env = dict(os.environ)
    env["DOUYIN_OPEN_CLI_AUTH_DIR"] = str(Path(auth_dir).expanduser().resolve())
    return env


def _first_non_empty(*values: Any) -> str:
    for value in values:
        if value is not None:
            text = str(value).strip()
            if text:
                return text
    return ""


def _coerce_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return default
        try:
            return int(float(text))
        except ValueError:
            return default
    return default


def _coerce_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _extract_cover_url(cover: Any) -> str:
    if isinstance(cover, str):
        return cover
    if isinstance(cover, dict):
        url_list = cover.get("UrlList") or cover.get("url_list")
        if isinstance(url_list, list):
            for item in url_list:
                if isinstance(item, str) and item.strip():
                    return item
        return _first_non_empty(cover.get("Url"), cover.get("url"), cover.get("Uri"), cover.get("uri"))
    if isinstance(cover, list):
        for item in cover:
            if isinstance(item, str) and item.strip():
                return item
    return ""


_SENSITIVE_DETAIL_KEYS = frozenset({
    "access_token",
    "refresh_token",
    "token",
    "secret",
    "client_secret",
    "private_key",
    "cookie",
    "authorization",
})


def _sanitize_details(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for key, value in obj.items():
            if str(key).lower() in _SENSITIVE_DETAIL_KEYS:
                cleaned[key] = "[REDACTED]"
            else:
                cleaned[key] = _sanitize_details(value)
        return cleaned
    if isinstance(obj, list):
        return [_sanitize_details(item) for item in obj]
    return obj


def _extract_log_id(payload: dict[str, Any], error_obj: dict[str, Any] | None = None) -> str | None:
    candidates: list[Any] = []
    if error_obj:
        details = error_obj.get("details") if isinstance(error_obj.get("details"), dict) else {}
        candidates.extend([error_obj.get("log_id"), error_obj.get("logId"), details.get("log_id"), details.get("LogID")])
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    extra = data.get("Extra") if isinstance(data.get("Extra"), dict) else {}
    base_resp = data.get("BaseResp") if isinstance(data.get("BaseResp"), dict) else {}
    candidates.extend([
        payload.get("log_id"),
        payload.get("LogID"),
        data.get("log_id"),
        data.get("LogID"),
        extra.get("logid"),
        base_resp.get("LogID"),
    ])
    log_id = _first_non_empty(*candidates)
    return log_id or None


def _classify_cli_error(
    payload: dict[str, Any],
    *,
    returncode: int,
    stderr: str,
    command: list[str],
) -> DouyinCLIError:
    raw_error = payload.get("error")
    error_obj = raw_error if isinstance(raw_error, dict) else {}
    data_obj = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    details_obj = error_obj.get("details") if isinstance(error_obj.get("details"), dict) else {}

    cli_code = _first_non_empty(
        error_obj.get("code"),
        payload.get("code"),
        data_obj.get("error_code"),
        data_obj.get("status_code"),
    )
    raw_message = _first_non_empty(
        error_obj.get("message"),
        raw_error if isinstance(raw_error, str) else None,
        payload.get("message"),
        data_obj.get("description"),
        data_obj.get("message"),
        stderr,
    )
    log_id = _extract_log_id(payload, error_obj)

    missing_scopes = [
        str(s)
        for s in (
            details_obj.get("missing_scopes")
            or data_obj.get("missing_scopes")
            or payload.get("missing_scopes")
            or []
        )
        if str(s).strip()
    ]

    upper_code = cli_code.upper()
    lower_msg = raw_message.lower()
    reason = _first_non_empty(
        details_obj.get("reason"),
        details_obj.get("reauthorization_reason"),
        data_obj.get("reauthorization_reason"),
    ).lower()

    detail_payload: dict[str, Any] = {
        "command": command[1:3],
        "returncode": returncode,
    }
    if details_obj:
        detail_payload["cli_details"] = _sanitize_details(details_obj)
    if raw_message:
        detail_payload["raw_message"] = raw_message

    if upper_code in {"REQUEST_TIMEOUT", "TIMEOUT", "REQUEST_CANCELED"} or "timed out" in lower_msg:
        return DouyinCLIError(
            "timeout",
            raw_message or "douyin-open-cli 请求超时或被取消",
            cli_error_code=cli_code or None,
            log_id=log_id,
            details=detail_payload,
        )

    if (
        missing_scopes
        or upper_code in {"SCOPE_INSUFFICIENT", "MISSING_SCOPE", "MISSING_SCOPES", "SCOPE_METADATA_MISSING", "PERMISSION_DENIED", "FORBIDDEN"}
        or "scope_insufficient" in lower_msg
        or "missing_scopes" in lower_msg
        or "scope" in reason and "missing" in reason
    ):
        scope_note = f"（缺少权限：{', '.join(missing_scopes)}）" if missing_scopes else ""
        return DouyinCLIError(
            "missing_scope",
            f"抖音 CLI 缺少接口所需授权范围{scope_note}，请重新扫码授权" + (f"：{raw_message}" if raw_message else ""),
            cli_error_code=cli_code or None,
            log_id=log_id,
            missing_scopes=missing_scopes,
            reauthorization_required=True,
            details=detail_payload,
        )

    if (
        upper_code in {"AUTH_REFRESH_FAILED", "TOKEN_EXPIRED", "AUTH_EXPIRED"}
        or "token_expired" in lower_msg
        or "token_expired" in reason
        or "refresh_failed" in lower_msg
    ):
        return DouyinCLIError(
            "auth_expired",
            "抖音 CLI 登录态已过期或续期失败，请重新扫码授权" + (f"：{raw_message}" if raw_message else ""),
            cli_error_code=cli_code or None,
            log_id=log_id,
            reauthorization_required=True,
            details=detail_payload,
        )

    if (
        upper_code in {"AUTH_REQUIRED", "UNAUTHORIZED", "CREDENTIALS_MISSING", "TOKEN_MISSING", "NOT_LOGGED_IN"}
        or "credentials_missing" in lower_msg
        or "token_missing" in lower_msg
        or "not logged in" in lower_msg
        or "auth_required" in lower_msg
    ):
        return DouyinCLIError(
            "auth_required",
            "抖音 CLI 尚未登录或本地凭据缺失，请先完成扫码登录" + (f"：{raw_message}" if raw_message else ""),
            cli_error_code=cli_code or None,
            log_id=log_id,
            reauthorization_required=True,
            details=detail_payload,
        )

    return DouyinCLIError(
        "api_failed",
        raw_message or f"douyin-open-cli 调用失败（退出码 {returncode}）",
        cli_error_code=cli_code or None,
        log_id=log_id,
        details=detail_payload,
    )


def _run_cli(
    args: list[str],
    *,
    cli_path: str | Path | None = None,
    auth_dir: str | Path | None = None,
    timeout: float = DEFAULT_CLI_TIMEOUT,
) -> dict[str, Any]:
    binary = resolve_douyin_cli(cli_path)
    cmd = [binary, *args, "--output", "json"]
    env = _build_env(auth_dir)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise DouyinCLIError(
            "cli_not_installed",
            f"无法启动 douyin-open-cli：{exc}",
            details={"binary": binary},
        ) from exc
    except OSError as exc:
        raise DouyinCLIError(
            "cli_not_installed",
            f"无法执行 douyin-open-cli：{exc}",
            details={"binary": binary},
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise DouyinCLIError(
            "timeout",
            f"douyin-open-cli 执行超时（{timeout}s）",
            details={"command": args[:2], "timeout": timeout},
        ) from exc

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()

    if not stdout:
        raise DouyinCLIError(
            "api_failed" if proc.returncode != 0 else "invalid_response",
            stderr or f"douyin-open-cli 未返回 JSON 输出（退出码 {proc.returncode}）",
            details={"command": args[:2], "returncode": proc.returncode, "stderr": stderr},
        )

    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        if proc.returncode != 0:
            raise DouyinCLIError(
                "api_failed",
                stderr or stdout or f"douyin-open-cli 返回非 JSON 错误（退出码 {proc.returncode}）",
                details={"command": args[:2], "returncode": proc.returncode, "stderr": stderr},
            ) from exc
        raise DouyinCLIError(
            "invalid_response",
            f"douyin-open-cli 返回了无法解析的 JSON：{exc}",
            details={"command": args[:2], "returncode": proc.returncode},
        ) from exc

    if not isinstance(payload, dict):
        raise DouyinCLIError(
            "invalid_response",
            "douyin-open-cli 返回的 JSON 顶层不是对象",
            details={"command": args[:2], "type": type(payload).__name__},
        )

    if payload.get("ok") is False or (payload.get("ok") is None and proc.returncode != 0):
        raise _classify_cli_error(payload, returncode=proc.returncode, stderr=stderr, command=cmd)

    return payload


def auth_status(
    *,
    cli_path: str | Path | None = None,
    auth_dir: str | Path | None = None,
    timeout: float = DEFAULT_CLI_TIMEOUT,
) -> dict[str, Any]:
    """Return normalized local login and scope status from ``douyin-open-cli auth status``."""
    payload = _run_cli(["auth", "status"], cli_path=cli_path, auth_dir=auth_dir, timeout=timeout)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    logged_in = bool(data.get("logged_in", False))
    missing_scopes = [str(s) for s in (data.get("missing_scopes") or []) if str(s).strip()]
    reauth_required = bool(data.get("reauthorization_required", False))
    credential_status = _first_non_empty(
        data.get("credential_status"),
        "valid" if logged_in else "unauthenticated",
    )
    return {
        "logged_in": logged_in,
        "needs_login": not logged_in,
        "credential_status": credential_status,
        "open_id": _coerce_str(data.get("open_id")),
        "expires_at": data.get("expires_at"),
        "missing_scopes": missing_scopes,
        "requested_scopes": [str(s) for s in (data.get("requested_scopes") or [])],
        "required_scopes": [str(s) for s in (data.get("required_scopes") or [])],
        "reauthorization_required": reauth_required,
        "reauthorization_reason": _coerce_str(data.get("reauthorization_reason")),
        "scope_verification": _coerce_str(data.get("scope_verification")),
        "raw": data,
    }


def _normalize_login_result(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    status = _first_non_empty(data.get("status"), "success" if data.get("logged_in") else "")
    logged_in = status == "success" or bool(data.get("logged_in", False))
    return {
        "status": status,
        "logged_in": logged_in,
        "qr_image_path": data.get("qr_image_path"),
        "verification_url": data.get("verification_url"),
        "expires_at": data.get("expires_at"),
        "retry_after_seconds": data.get("retry_after_seconds"),
        "open_id": _coerce_str(data.get("open_id")),
        "raw": data,
    }


def auth_login_begin(
    *,
    force: bool = False,
    key_dir: str | Path | None = None,
    cli_path: str | Path | None = None,
    auth_dir: str | Path | None = None,
    timeout: float = DEFAULT_CLI_TIMEOUT,
) -> dict[str, Any]:
    """Start non-blocking QR login via ``douyin-open-cli auth login --begin``."""
    args = ["auth", "login", "--begin"]
    if force:
        args.append("--force")
    if key_dir is not None:
        args.extend(["--key-dir", str(key_dir)])
    payload = _run_cli(args, cli_path=cli_path, auth_dir=auth_dir, timeout=timeout)
    return _normalize_login_result(payload)


def auth_login_complete(
    *,
    key_dir: str | Path | None = None,
    cli_path: str | Path | None = None,
    auth_dir: str | Path | None = None,
    timeout: float = DEFAULT_CLI_TIMEOUT,
) -> dict[str, Any]:
    """Poll a pending QR login once via ``douyin-open-cli auth login --complete``."""
    args = ["auth", "login", "--complete"]
    if key_dir is not None:
        args.extend(["--key-dir", str(key_dir)])
    payload = _run_cli(args, cli_path=cli_path, auth_dir=auth_dir, timeout=timeout)
    return _normalize_login_result(payload)


def normalize_aweme_item(item: dict[str, Any], *, fetched_at: str | None = None) -> dict[str, Any]:
    """Normalize a single ``AwemeList`` entry per architecture doc §0.5."""
    base = item.get("BaseInfo") if isinstance(item.get("BaseInfo"), dict) else {}
    stats = item.get("StatisticsInfo") if isinstance(item.get("StatisticsInfo"), dict) else {}
    video = item.get("VideoInfo") if isinstance(item.get("VideoInfo"), dict) else {}
    status = item.get("StatusInfo") if isinstance(item.get("StatusInfo"), dict) else {}
    marker = item.get("MarkerInfo") if isinstance(item.get("MarkerInfo"), dict) else {}
    share = item.get("ShareInfo") if isinstance(item.get("ShareInfo"), dict) else {}

    timestamp = fetched_at or datetime.now(timezone.utc).isoformat()
    return {
        "work_id": _coerce_str(base.get("Id")),
        "group_id": _coerce_str(base.get("GroupId")),
        "open_user_id": _coerce_str(base.get("OpenUserId")),
        "title": _coerce_str(base.get("ItemTitle") if base.get("ItemTitle") is not None else base.get("Title")),
        "desc": _coerce_str(base.get("Desc")),
        "caption": _coerce_str(base.get("Caption")),
        "create_time_ms": _coerce_int(base.get("CreateTime"), 0),
        "cover_url": _extract_cover_url(video.get("Cover")),
        "share_url": _coerce_str(share.get("Url")),
        "digg_count": _coerce_int(stats.get("DiggCountI64") if stats.get("DiggCountI64") is not None else stats.get("DiggCount"), 0),
        "comment_count": _coerce_int(stats.get("CommentCountI64") if stats.get("CommentCountI64") is not None else stats.get("CommentCount"), 0),
        "share_count": _coerce_int(stats.get("ShareCountI64") if stats.get("ShareCountI64") is not None else stats.get("ShareCount"), 0),
        "collect_count": _coerce_int(stats.get("CollectCount") if stats.get("CollectCount") is not None else stats.get("CollectCountI64"), 0),
        "is_user_digged": bool(status.get("IsUserDigged", False)),
        "is_collected": bool(marker.get("IsCollected", False)),
        "src": "cli",
        "fetched_at": timestamp,
    }


def _extract_video_list_data(payload: dict[str, Any]) -> dict[str, Any]:
    outer_data = payload.get("data")
    if not isinstance(outer_data, dict):
        raise DouyinCLIError("invalid_response", "video list 响应缺少 data 对象")

    base_resp = outer_data.get("BaseResp")
    if isinstance(base_resp, dict):
        status_code = _coerce_int(base_resp.get("StatusCode"), 0)
        if status_code != 0:
            msg = _first_non_empty(base_resp.get("StatusMessage"), f"服务端业务错误（StatusCode={status_code}）")
            raise _classify_cli_error(
                {"error": {"code": str(status_code), "message": msg}, "data": outer_data},
                returncode=0,
                stderr="",
                command=["douyin-open-cli", "video", "list"],
            )

    inner = outer_data.get("data")
    if isinstance(inner, dict):
        return inner
    return outer_data


def fetch_video_list(
    cursor: int = 0,
    count: int = DEFAULT_COUNT,
    max_pages: int | None = DEFAULT_MAX_PAGES,
    *,
    min_time: int = 0,
    extra: str = "",
    media_type: str = "",
    cli_path: str | Path | None = None,
    auth_dir: str | Path | None = None,
    timeout: float = DEFAULT_CLI_TIMEOUT,
    fetched_at: str | None = None,
) -> dict[str, Any]:
    """Fetch and normalize published videos via ``douyin-open-cli video list``.

    Paginates serially by passing the previous page's ``Cursor`` as ``--max-time``
    while ``HasMore`` is true and ``pages < max_pages``.
    """
    page_size = max(1, min(int(count), MAX_COUNT))
    if max_pages is not None and max_pages <= 0:
        raise ValueError("max_pages must be positive or None")

    snapshot_ts = fetched_at or datetime.now(timezone.utc).isoformat()
    current_cursor = int(cursor or 0)
    pages_fetched = 0
    has_more = False
    seen_work_ids: set[str] = set()
    items: list[dict[str, Any]] = []
    collected_item_ids: list[str] = []

    while True:
        args = ["video", "list", "--count", str(page_size)]
        if current_cursor > 0:
            args.extend(["--max-time", str(current_cursor)])
        if min_time > 0:
            args.extend(["--min-time", str(int(min_time))])
        if extra:
            args.extend(["--extra", extra])
        if media_type:
            args.extend(["--type", media_type])

        payload = _run_cli(args, cli_path=cli_path, auth_dir=auth_dir, timeout=timeout)
        page_data = _extract_video_list_data(payload)
        pages_fetched += 1

        raw_list = page_data.get("AwemeList")
        if raw_list is None:
            raw_list = []
        if not isinstance(raw_list, list):
            raise DouyinCLIError("invalid_response", "video list 返回的 AwemeList 不是数组")

        for raw_item in raw_list:
            if not isinstance(raw_item, dict):
                continue
            normalized = normalize_aweme_item(raw_item, fetched_at=snapshot_ts)
            work_id = normalized["work_id"]
            if work_id:
                if work_id in seen_work_ids:
                    continue
                seen_work_ids.add(work_id)
            items.append(normalized)

        raw_item_ids = page_data.get("ItemIds")
        if isinstance(raw_item_ids, list):
            for raw_id in raw_item_ids:
                sid = _coerce_str(raw_id)
                if sid and sid not in collected_item_ids:
                    collected_item_ids.append(sid)

        has_more = bool(page_data.get("HasMore", False))
        next_cursor = _coerce_int(page_data.get("Cursor"), 0)

        if not has_more:
            current_cursor = next_cursor
            break
        if next_cursor <= 0 or next_cursor == current_cursor:
            current_cursor = next_cursor
            break
        current_cursor = next_cursor
        if max_pages is not None and pages_fetched >= max_pages:
            break

    return {
        "items": items,
        "count": len(items),
        "cursor": current_cursor,
        "has_more": has_more,
        "pages": pages_fetched,
        "item_ids": collected_item_ids,
        "src": "cli",
        "fetched_at": snapshot_ts,
    }


def _snapshot_date_str(fetched_at: str | None, snapshot_date: str | None = None) -> str:
    if snapshot_date:
        return snapshot_date
    if fetched_at:
        try:
            dt = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
            return dt.date().isoformat()
        except ValueError:
            pass
    return datetime.now(timezone.utc).date().isoformat()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def save_works_snapshot(
    works: dict[str, Any] | list[dict[str, Any]],
    *,
    base_dir: str | Path | None = None,
    snapshot_date: str | None = None,
    fetched_at: str | None = None,
) -> dict[str, Any]:
    """Persist daily (``YYYY-MM-DD.json``) and ``latest.json`` snapshots."""
    target_dir = Path(base_dir) if base_dir is not None else DEFAULT_WORKS_DIR

    if isinstance(works, list):
        items = list(works)
        ts = fetched_at or (items[0].get("fetched_at") if items else None) or datetime.now(timezone.utc).isoformat()
        cursor = 0
        has_more = False
        pages = 1
        item_ids: list[str] = []
    else:
        items = list(works.get("items") or [])
        ts = fetched_at or works.get("fetched_at") or datetime.now(timezone.utc).isoformat()
        cursor = _coerce_int(works.get("cursor"), 0)
        has_more = bool(works.get("has_more", False))
        pages = _coerce_int(works.get("pages"), 1)
        item_ids = list(works.get("item_ids") or [])

    day = _snapshot_date_str(ts, snapshot_date)
    open_user_id = next((str(item.get("open_user_id") or "") for item in items if item.get("open_user_id")), "")

    snapshot = {
        "schema_version": 1,
        "platform": "douyin",
        "src": "cli",
        "snapshot_date": day,
        "fetched_at": ts,
        "open_user_id": open_user_id,
        "count": len(items),
        "cursor": cursor,
        "has_more": has_more,
        "pages": pages,
        "item_ids": item_ids,
        "items": items,
    }

    daily_path = target_dir / f"{day}.json"
    latest_path = target_dir / "latest.json"
    _atomic_write_json(daily_path, snapshot)
    _atomic_write_json(latest_path, snapshot)

    return {
        "snapshot": snapshot,
        "daily_path": daily_path,
        "latest_path": latest_path,
    }


def _read_snapshot(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def load_latest_snapshot(*, base_dir: str | Path | None = None) -> dict[str, Any] | None:
    """Load ``latest.json`` from the Douyin works snapshot directory, or None if absent."""
    target_dir = Path(base_dir) if base_dir is not None else DEFAULT_WORKS_DIR
    return _read_snapshot(target_dir / "latest.json")


def load_daily_snapshot(snapshot_date: str, *, base_dir: str | Path | None = None) -> dict[str, Any] | None:
    """Load ``YYYY-MM-DD.json`` from the Douyin works snapshot directory, or None if absent."""
    target_dir = Path(base_dir) if base_dir is not None else DEFAULT_WORKS_DIR
    return _read_snapshot(target_dir / f"{snapshot_date}.json")


def sync_video_list(
    *,
    cursor: int = 0,
    count: int = DEFAULT_COUNT,
    max_pages: int | None = DEFAULT_MAX_PAGES,
    min_time: int = 0,
    base_dir: str | Path | None = None,
    snapshot_date: str | None = None,
    cli_path: str | Path | None = None,
    auth_dir: str | Path | None = None,
    timeout: float = DEFAULT_CLI_TIMEOUT,
) -> dict[str, Any]:
    """Fetch video list from ``douyin-open-cli`` and persist daily + latest snapshots."""
    result = fetch_video_list(
        cursor=cursor,
        count=count,
        max_pages=max_pages,
        min_time=min_time,
        cli_path=cli_path,
        auth_dir=auth_dir,
        timeout=timeout,
    )
    saved = save_works_snapshot(
        result,
        base_dir=base_dir,
        snapshot_date=snapshot_date,
        fetched_at=result["fetched_at"],
    )
    return {
        **result,
        "snapshot_date": saved["snapshot"]["snapshot_date"],
        "daily_path": saved["daily_path"],
        "latest_path": saved["latest_path"],
    }
