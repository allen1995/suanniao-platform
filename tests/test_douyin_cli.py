"""Unit tests for easel.integrations.douyin_cli."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from easel.integrations import (  # noqa: E402
    DouyinCLIError,
    auth_login_begin,
    auth_login_complete,
    auth_status,
    fetch_video_list,
    load_daily_snapshot,
    load_latest_snapshot,
    normalize_aweme_item,
    resolve_douyin_cli,
    save_works_snapshot,
    sync_video_list,
)

REQUIRED_WORK_KEYS = {
    "work_id",
    "group_id",
    "open_user_id",
    "title",
    "desc",
    "caption",
    "create_time_ms",
    "cover_url",
    "share_url",
    "digg_count",
    "comment_count",
    "share_count",
    "collect_count",
    "is_user_digged",
    "is_collected",
    "src",
    "fetched_at",
}


def _completed(payload: dict | str, *, returncode: int = 0, stderr: str = "") -> SimpleNamespace:
    stdout = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _make_aweme(index: int, *, cover_as_dict: bool = False) -> dict:
    cover = (
        {"UrlList": [f"https://cdn.example.com/cover-{index}.jpg"]}
        if cover_as_dict
        else f"https://cdn.example.com/cover-{index}.jpg"
    )
    return {
        "BaseInfo": {
            "Id": f"740000000000000{index:02d}",
            "GroupId": f"740000000000001{index:02d}",
            "OpenUserId": "_000d27vVWM6iThZ3sctPEtfl88aG5XL-zMN",
            "ItemTitle": f"蒜鸟测试作品标题 {index}",
            "Desc": f"作品正文描述 {index} #蒜鸟",
            "Caption": f"字幕摘要 {index}",
            "CreateTime": 1733500000000 + index * 60_000,
        },
        "StatisticsInfo": {
            "DiggCountI64": 100 + index,
            "CommentCountI64": 10 + index,
            "ShareCountI64": 5 + index,
            "CollectCount": 20 + index,
        },
        "VideoInfo": {"Cover": cover},
        "StatusInfo": {"IsUserDigged": index % 2 == 0},
        "MarkerInfo": {"IsCollected": index % 3 == 0},
        "ShareInfo": {"Url": f"https://www.douyin.com/video/740000000000000{index:02d}"},
    }


def test_resolve_douyin_cli_missing_raises(monkeypatch, tmp_path):
    monkeypatch.delenv("DOUYIN_OPEN_CLI_BIN", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "missing-local"))
    monkeypatch.setattr("easel.integrations.douyin_cli.shutil.which", lambda _: None)

    with pytest.raises(DouyinCLIError) as exc_info:
        resolve_douyin_cli()

    assert exc_info.value.code == "cli_not_installed"


def test_subprocess_file_not_found_raises_cli_not_installed(monkeypatch):
    def fake_run(*args, **kwargs):
        raise FileNotFoundError("No such file")

    monkeypatch.setattr("easel.integrations.douyin_cli.subprocess.run", fake_run)

    with pytest.raises(DouyinCLIError) as exc_info:
        auth_status(cli_path="douyin-open-cli")

    assert exc_info.value.code == "cli_not_installed"


def test_auth_status_parses_expired_and_valid_states(monkeypatch):
    monkeypatch.setattr("easel.integrations.douyin_cli.resolve_douyin_cli", lambda _=None: "douyin-open-cli")

    expired_payload = {
        "ok": True,
        "data": {
            "credential_status": "expired",
            "expires_at": "2026-12-07T13:31:03.773173+08:00",
            "logged_in": False,
            "missing_scopes": [],
            "open_id": "_000d27vVWM6iThZ3sctPEtfl88aG5XL-zMN",
            "reauthorization_reason": "token_expired",
            "reauthorization_required": True,
            "requested_scopes": ["user_info", "user.video.engagement.records", "user.video.list.info"],
            "required_scopes": ["user_info", "user.video.engagement.records", "user.video.list.info"],
            "scope_verification": "requested_only",
        },
        "meta": {"schema_version": "1"},
    }
    monkeypatch.setattr("easel.integrations.douyin_cli.subprocess.run", lambda *a, **kw: _completed(expired_payload))

    status = auth_status()
    assert status["logged_in"] is False
    assert status["needs_login"] is True
    assert status["credential_status"] == "expired"
    assert status["reauthorization_required"] is True
    assert status["reauthorization_reason"] == "token_expired"
    assert status["open_id"] == "_000d27vVWM6iThZ3sctPEtfl88aG5XL-zMN"
    assert "user.video.list.info" in status["required_scopes"]


def test_auth_login_begin_and_complete_with_auth_dir(monkeypatch, tmp_path):
    monkeypatch.setattr("easel.integrations.douyin_cli.resolve_douyin_cli", lambda _=None: "douyin-open-cli")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs.get("env")))
        if "--begin" in cmd:
            return _completed({
                "ok": True,
                "data": {
                    "status": "pending",
                    "qr_image_path": str(tmp_path / "qr.png"),
                    "verification_url": "https://open.douyin.com/qr/abc",
                    "expires_at": "2026-12-08T04:10:00+08:00",
                    "retry_after_seconds": 3,
                },
            })
        return _completed({
            "ok": True,
            "data": {
                "status": "success",
                "logged_in": True,
                "open_id": "_000user",
                "expires_at": "2026-12-09T04:10:00+08:00",
            },
        })

    monkeypatch.setattr("easel.integrations.douyin_cli.subprocess.run", fake_run)
    auth_dir = tmp_path / "auth-state"

    begin_res = auth_login_begin(force=True, auth_dir=auth_dir)
    assert begin_res["status"] == "pending"
    assert begin_res["logged_in"] is False
    assert begin_res["qr_image_path"] == str(tmp_path / "qr.png")
    assert begin_res["verification_url"] == "https://open.douyin.com/qr/abc"
    assert begin_res["retry_after_seconds"] == 3

    complete_res = auth_login_complete(auth_dir=auth_dir)
    assert complete_res["status"] == "success"
    assert complete_res["logged_in"] is True
    assert complete_res["open_id"] == "_000user"

    assert "--force" in calls[0][0]
    assert calls[0][1]["DOUYIN_OPEN_CLI_AUTH_DIR"] == str(auth_dir.resolve())
    assert calls[1][0][:4] == ["douyin-open-cli", "auth", "login", "--complete"]


def test_fetch_video_list_pagination_and_12_items_normalization(monkeypatch):
    monkeypatch.setattr("easel.integrations.douyin_cli.resolve_douyin_cli", lambda _=None: "douyin-open-cli")
    invocations = []

    page1_items = [_make_aweme(i, cover_as_dict=(i % 2 == 0)) for i in range(1, 8)]
    # Include item 7 again on page 2 to verify cross-page dedup, plus items 8..12 (12 unique total).
    page2_items = [_make_aweme(7)] + [_make_aweme(i) for i in range(8, 13)]

    def fake_run(cmd, **kwargs):
        invocations.append(cmd)
        if "--max-time" not in cmd:
            return _completed({
                "ok": True,
                "data": {
                    "data": {
                        "AwemeList": page1_items,
                        "Cursor": 1733500400000,
                        "HasMore": True,
                        "ItemIds": [item["BaseInfo"]["Id"] for item in page1_items],
                    },
                    "BaseResp": {"StatusCode": 0},
                },
            })
        return _completed({
            "ok": True,
            "data": {
                "data": {
                    "AwemeList": page2_items,
                    "Cursor": 1733500000000,
                    "HasMore": False,
                    "ItemIds": [item["BaseInfo"]["Id"] for item in page2_items],
                },
                "BaseResp": {"StatusCode": 0},
            },
        })

    monkeypatch.setattr("easel.integrations.douyin_cli.subprocess.run", fake_run)

    result = fetch_video_list(cursor=0, count=50, max_pages=5, fetched_at="2026-12-08T04:05:00+00:00")

    assert len(invocations) == 2
    assert invocations[0] == ["douyin-open-cli", "video", "list", "--count", "30", "--output", "json"]
    assert invocations[1] == [
        "douyin-open-cli",
        "video",
        "list",
        "--count",
        "30",
        "--max-time",
        "1733500400000",
        "--output",
        "json",
    ]
    assert result["pages"] == 2
    assert result["has_more"] is False
    assert result["cursor"] == 1733500000000
    assert result["count"] == 12
    assert len(result["items"]) == 12

    for idx, work in enumerate(result["items"], start=1):
        assert set(work.keys()) == REQUIRED_WORK_KEYS
        assert work["work_id"] == f"740000000000000{idx:02d}"
        assert work["group_id"] == f"740000000000001{idx:02d}"
        assert work["open_user_id"] == "_000d27vVWM6iThZ3sctPEtfl88aG5XL-zMN"
        assert work["title"] == f"蒜鸟测试作品标题 {idx}"
        assert work["desc"] == f"作品正文描述 {idx} #蒜鸟"
        assert work["caption"] == f"字幕摘要 {idx}"
        assert work["create_time_ms"] == 1733500000000 + idx * 60_000
        assert work["cover_url"] == f"https://cdn.example.com/cover-{idx}.jpg"
        assert work["share_url"] == f"https://www.douyin.com/video/740000000000000{idx:02d}"
        assert work["digg_count"] == 100 + idx
        assert work["comment_count"] == 10 + idx
        assert work["share_count"] == 5 + idx
        assert work["collect_count"] == 20 + idx
        assert work["is_user_digged"] is (idx % 2 == 0)
        assert work["is_collected"] is (idx % 3 == 0)
        assert work["src"] == "cli"
        assert work["fetched_at"] == "2026-12-08T04:05:00+00:00"


def test_fetch_video_list_respects_max_pages_and_cursor_guard(monkeypatch):
    monkeypatch.setattr("easel.integrations.douyin_cli.resolve_douyin_cli", lambda _=None: "douyin-open-cli")

    def fake_run(cmd, **kwargs):
        return _completed({
            "ok": True,
            "data": {
                "data": {
                    "AwemeList": [_make_aweme(1)],
                    "Cursor": 1733500100000,
                    "HasMore": True,
                }
            },
        })

    monkeypatch.setattr("easel.integrations.douyin_cli.subprocess.run", fake_run)

    # First call stops at max_pages=1
    res1 = fetch_video_list(cursor=0, count=10, max_pages=1)
    assert res1["pages"] == 1
    assert res1["has_more"] is True
    assert res1["cursor"] == 1733500100000

    # Passing the same cursor again stops after 1 page instead of looping infinitely
    res2 = fetch_video_list(cursor=1733500100000, count=10, max_pages=5)
    assert res2["pages"] == 1


def test_snapshot_persistence_daily_and_latest(monkeypatch, tmp_path):
    monkeypatch.setattr("easel.integrations.douyin_cli.resolve_douyin_cli", lambda _=None: "douyin-open-cli")
    items = [_make_aweme(i) for i in range(1, 11)]

    monkeypatch.setattr(
        "easel.integrations.douyin_cli.subprocess.run",
        lambda *a, **kw: _completed({
            "ok": True,
            "data": {"data": {"AwemeList": items, "Cursor": 0, "HasMore": False}},
        }),
    )

    works_dir = tmp_path / "outputs" / "_data" / "works" / "douyin"
    synced = sync_video_list(base_dir=works_dir, snapshot_date="2026-12-08")

    assert synced["count"] == 10
    assert synced["daily_path"] == works_dir / "2026-12-08.json"
    assert synced["latest_path"] == works_dir / "latest.json"
    assert synced["daily_path"].is_file()
    assert synced["latest_path"].is_file()
    assert [p.name for p in works_dir.iterdir() if p.name.endswith(".tmp")] == []

    latest = load_latest_snapshot(base_dir=works_dir)
    daily = load_daily_snapshot("2026-12-08", base_dir=works_dir)
    assert latest is not None and daily is not None
    assert latest["platform"] == "douyin"
    assert latest["src"] == "cli"
    assert latest["count"] == 10
    assert latest["items"] == daily["items"]

    # Also verify save_works_snapshot accepts a plain normalized item list
    normalized_one = normalize_aweme_item(_make_aweme(99), fetched_at="2026-12-09T01:00:00+00:00")
    saved = save_works_snapshot([normalized_one], base_dir=works_dir)
    assert saved["daily_path"] == works_dir / "2026-12-09.json"
    assert load_latest_snapshot(base_dir=works_dir)["count"] == 1


@pytest.mark.parametrize(
    "cli_error_payload,expected_code,expected_auth",
    [
        (
            {
                "ok": False,
                "error": {
                    "code": "AUTH_REQUIRED",
                    "message": "credentials_missing: login required",
                    "log_id": "20261208040100AABB",
                    "details": {"access_token": "secret-token-should-redact"},
                },
            },
            "auth_required",
            True,
        ),
        (
            {
                "ok": False,
                "error": {
                    "code": "AUTH_REFRESH_FAILED",
                    "message": "token_expired and refresh token invalid",
                    "log_id": "20261208040101CCDD",
                },
            },
            "auth_expired",
            True,
        ),
    ],
)
def test_error_class_auth_expired_and_unauthenticated(monkeypatch, cli_error_payload, expected_code, expected_auth):
    monkeypatch.setattr("easel.integrations.douyin_cli.resolve_douyin_cli", lambda _=None: "douyin-open-cli")
    monkeypatch.setattr(
        "easel.integrations.douyin_cli.subprocess.run",
        lambda *a, **kw: _completed(cli_error_payload, returncode=1),
    )

    with pytest.raises(DouyinCLIError) as exc_info:
        fetch_video_list()

    err = exc_info.value
    assert err.code == expected_code
    assert err.is_auth_error is expected_auth
    assert err.reauthorization_required is True
    assert err.log_id == cli_error_payload["error"]["log_id"]
    serialized = json.dumps(err.to_dict(), ensure_ascii=False)
    assert "secret-token-should-redact" not in serialized


def test_error_class_missing_scope_and_api_failures(monkeypatch):
    monkeypatch.setattr("easel.integrations.douyin_cli.resolve_douyin_cli", lambda _=None: "douyin-open-cli")

    # 1) Missing scope error
    monkeypatch.setattr(
        "easel.integrations.douyin_cli.subprocess.run",
        lambda *a, **kw: _completed(
            {
                "ok": False,
                "error": {
                    "code": "SCOPE_INSUFFICIENT",
                    "message": "missing required scope",
                    "log_id": "log-scope-1",
                    "details": {"missing_scopes": ["user.video.list.info"]},
                },
            },
            returncode=1,
        ),
    )
    with pytest.raises(DouyinCLIError) as scope_exc:
        fetch_video_list()
    assert scope_exc.value.code == "missing_scope"
    assert scope_exc.value.is_scope_error is True
    assert scope_exc.value.missing_scopes == ["user.video.list.info"]
    assert scope_exc.value.log_id == "log-scope-1"

    # 2) Upstream API failure / BaseResp non-zero
    monkeypatch.setattr(
        "easel.integrations.douyin_cli.subprocess.run",
        lambda *a, **kw: _completed({
            "ok": True,
            "data": {"BaseResp": {"StatusCode": 5001, "StatusMessage": "upstream busy", "LogID": "log-api-2"}},
        }),
    )
    with pytest.raises(DouyinCLIError) as api_exc:
        fetch_video_list()
    assert api_exc.value.code == "api_failed"
    assert api_exc.value.log_id == "log-api-2"

    # 3) Subprocess timeout
    def raise_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=5)

    monkeypatch.setattr("easel.integrations.douyin_cli.subprocess.run", raise_timeout)
    with pytest.raises(DouyinCLIError) as timeout_exc:
        fetch_video_list(timeout=5)
    assert timeout_exc.value.code == "timeout"

    # 4) Invalid JSON response
    monkeypatch.setattr(
        "easel.integrations.douyin_cli.subprocess.run",
        lambda *a, **kw: _completed("not-json", returncode=0),
    )
    with pytest.raises(DouyinCLIError) as bad_json_exc:
        fetch_video_list()
    assert bad_json_exc.value.code == "invalid_response"
