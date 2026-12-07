"""Comprehensive tests for M4/M10 snapshot schemas, persistence, 7d deltas, and 3-level dedup."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from easel.snapshots import (
    AccountSnapshot,
    SnapshotStore,
    WorkSnapshot,
    WorksDailySnapshot,
    dedup_works,
    dedup_works_with_report,
    match_work_level,
    merge_account_snapshots,
    merge_work_snapshots,
    normalize_share_url,
    normalize_title,
)


def _ms(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp() * 1000)


# --------------------------------------------------------------------------- #
# 1. Schema validation
# --------------------------------------------------------------------------- #
def test_account_snapshot_schema_and_provenance():
    snap = AccountSnapshot(
        platform="Douyin",
        account_id="acc_001",
        nickname="蒜鸟日记",
        followers=1200,
        following=35,
        total_likes=48000,
        works_count=None,
        src="playwright",
        fetched_at="2026-12-07T08:30:00Z",
    )
    assert snap.platform == "douyin"
    assert snap.date == "2026-12-07"
    assert snap.deltas_7d is None
    assert snap.followers_delta_7d is None
    assert snap.field_sources == {
        "nickname": "playwright",
        "followers": "playwright",
        "following": "playwright",
        "total_likes": "playwright",
    }


def test_work_snapshot_cli_schema_leaves_play_count_nullable():
    work = WorkSnapshot(
        work_id="7300112233445566778",
        platform="douyin",
        group_id="7300112233445566778",
        open_user_id="open_u_1",
        title="武汉蒜鸟文创开箱",
        desc="今天拆一只会说武汉话的蒜鸟 #文创",
        create_time_ms=_ms(2026, 12, 7, 10, 0),
        cover_url="https://p3.douyinpic.com/cover.jpg",
        share_url="https://www.douyin.com/video/7300112233445566778",
        play_count=None,
        digg_count=0,
        comment_count=12,
        share_count=3,
        collect_count=8,
        is_user_digged=False,
        is_collected=True,
        src="cli",
        fetched_at="2026-12-07T12:00:00+00:00",
    )
    assert work.play_count is None
    assert work.digg_count == 0
    assert "play_count" not in work.field_sources
    assert work.field_sources["digg_count"] == "cli"
    assert work.field_sources["title"] == "cli"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"platform": "douyin", "account_id": "a1", "src": "unknown"},
        {"platform": "", "account_id": "a1", "src": "cli"},
        {"platform": "douyin", "account_id": " ", "src": "cli"},
        {"platform": "douyin", "account_id": "a1", "src": "cli", "followers": -1},
        {"platform": "douyin", "account_id": "a1", "src": "cli", "followers": True},
        {"platform": "douyin", "account_id": "a1", "src": "cli", "date": "2026/12/07"},
        {
            "platform": "douyin",
            "account_id": "a1",
            "src": "cli",
            "fetched_at": "2026-12-07T12:00:00",  # naive datetime rejected
        },
    ],
)
def test_account_snapshot_rejects_invalid_inputs(kwargs):
    with pytest.raises(ValidationError):
        AccountSnapshot(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"work_id": "", "platform": "douyin", "src": "cli"},
        {"work_id": "w1", "platform": "douyin", "src": "api"},
        {"work_id": "w1", "platform": "douyin", "src": "playwright", "play_count": -5},
        {"work_id": "w1", "platform": "douyin", "src": "playwright", "play_count": False},
        {"work_id": "w1", "platform": "douyin", "src": "cli", "digg_count": True},
    ],
)
def test_work_snapshot_rejects_invalid_inputs(kwargs):
    with pytest.raises(ValidationError):
        WorkSnapshot(**kwargs)


def test_works_daily_snapshot_rejects_mixed_platforms():
    work = WorkSnapshot(work_id="w1", platform="xiaohongshu", src="playwright")
    with pytest.raises(ValidationError):
        WorksDailySnapshot(platform="douyin", date="2026-12-07", works=[work])


# --------------------------------------------------------------------------- #
# 2. Persistence & 7-day delta handling (no fake 0s, no interpolation)
# --------------------------------------------------------------------------- #
def test_account_snapshot_persistence_and_no_bom(tmp_path):
    store = SnapshotStore(tmp_path)
    snap = AccountSnapshot(
        platform="douyin",
        account_id="acc_sn",
        date="2026-12-07",
        followers=1000,
        following=10,
        total_likes=5000,
        works_count=20,
        src="playwright",
        fetched_at="2026-12-07T10:00:00Z",
    )
    saved = store.save_account_snapshot(snap)

    day_file = tmp_path / "accounts" / "douyin" / "acc_sn" / "2026-12-07.json"
    latest_file = tmp_path / "accounts" / "douyin" / "acc_sn" / "latest.json"
    assert day_file.is_file()
    assert latest_file.is_file()
    assert not day_file.read_bytes().startswith(b"\xef\xbb\xbf")

    loaded_day = store.load_account_snapshot("douyin", "acc_sn", "2026-12-07")
    loaded_latest = store.load_account_snapshot("douyin", "acc_sn")
    assert loaded_day == saved == loaded_latest
    # Insufficient history -> 7d deltas MUST be None, never 0
    assert saved.followers_delta_7d is None
    assert saved.following_delta_7d is None
    assert saved.total_likes_delta_7d is None
    assert saved.works_count_delta_7d is None
    assert saved.delta_7d_baseline_date is None
    assert saved.deltas_7d is None


def test_account_backfill_does_not_overwrite_newer_latest(tmp_path):
    store = SnapshotStore(tmp_path)
    store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_1",
            date="2026-12-08",
            followers=200,
            src="playwright",
            fetched_at="2026-12-08T10:00:00Z",
        )
    )
    store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_1",
            date="2026-12-01",
            followers=120,
            src="playwright",
            fetched_at="2026-12-01T10:00:00Z",
        )
    )
    latest = store.load_account_snapshot("douyin", "acc_1")
    assert latest is not None
    assert latest.date == "2026-12-08"
    assert latest.followers == 200


def test_account_7d_deltas_never_fake_zero_or_interpolate_missing_days(tmp_path):
    store = SnapshotStore(tmp_path)

    # Save T-10 (2026-11-28) and T-3 (2026-12-05), skipping T-7 (2026-12-01).
    for snap_date, followers, likes in (
        ("2026-11-28", 100, 500),
        ("2026-12-05", 170, 850),
    ):
        store.save_account_snapshot(
            AccountSnapshot(
                platform="douyin",
                account_id="acc_gap",
                date=snap_date,
                followers=followers,
                total_likes=likes,
                src="playwright",
                fetched_at=f"{snap_date}T09:00:00Z",
            )
        )

    # Save T (2026-12-08): T-7 (2026-12-01) is missing! Must NOT interpolate from T-10/T-3 or fake 0.
    day_t = store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_gap",
            date="2026-12-08",
            followers=220,
            total_likes=1100,
            works_count=12,
            src="playwright",
            fetched_at="2026-12-08T09:00:00Z",
        )
    )
    assert day_t.delta_7d_baseline_date is None
    assert day_t.followers_delta_7d is None
    assert day_t.total_likes_delta_7d is None
    assert day_t.works_count_delta_7d is None
    assert day_t.deltas_7d is None

    # Persisted list must contain only the 3 real days (no synthesized/interpolated days).
    listed = store.list_account_snapshots("douyin", "acc_gap")
    assert [s.date for s in listed] == ["2026-11-28", "2026-12-05", "2026-12-08"]

    # Now provide real T-7 (2026-12-01), with works_count=None and following=30 (unchanged).
    store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_gap",
            date="2026-12-01",
            followers=150,
            following=30,
            total_likes=700,
            works_count=None,
            src="playwright",
            fetched_at="2026-12-01T09:00:00Z",
        )
    )
    recomputed = store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_gap",
            date="2026-12-08",
            followers=220,
            following=30,
            total_likes=1100,
            works_count=12,
            src="playwright",
            fetched_at="2026-12-08T09:00:00Z",
        )
    )
    assert recomputed.delta_7d_baseline_date == "2026-12-01"
    assert recomputed.followers_delta_7d == 70  # 220 - 150
    assert recomputed.following_delta_7d == 0   # real 0 change (30 - 30)
    assert recomputed.total_likes_delta_7d == 400  # 1100 - 700
    assert recomputed.works_count_delta_7d is None  # baseline works_count was None, never fake 0!


def test_account_snapshot_merge_cli_and_playwright_with_deltas(tmp_path):
    store = SnapshotStore(tmp_path)
    store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_m",
            date="2026-12-01",
            followers=100,
            following=10,
            total_likes=500,
            works_count=5,
            src="merged",
            field_sources={
                "followers": "playwright",
                "following": "playwright",
                "total_likes": "playwright",
                "works_count": "cli",
            },
            fetched_at="2026-12-01T10:00:00Z",
        )
    )
    # 2026-12-08: Playwright arrives first, then CLI contributes authoritative works_count.
    store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_m",
            date="2026-12-08",
            followers=165,
            following=12,
            total_likes=900,
            works_count=7,
            src="playwright",
            fetched_at="2026-12-08T09:00:00Z",
        ),
        merge_existing=True,
    )
    final = store.save_account_snapshot(
        AccountSnapshot(
            platform="douyin",
            account_id="acc_m",
            date="2026-12-08",
            works_count=8,  # authoritative CLI count
            src="cli",
            fetched_at="2026-12-08T09:05:00Z",
        ),
        merge_existing=True,
    )
    assert final.src == "merged"
    assert final.followers == 165
    assert final.works_count == 8
    assert final.field_sources["followers"] == "playwright"
    assert final.field_sources["works_count"] == "cli"
    assert final.followers_delta_7d == 65
    assert final.works_count_delta_7d == 3


def test_store_rejects_path_traversal(tmp_path):
    store = SnapshotStore(tmp_path)
    with pytest.raises(ValueError):
        store.account_dir("douyin", "../escape")
    with pytest.raises(ValueError):
        store.works_dir("..")


# --------------------------------------------------------------------------- #
# 3. 3-level deduplication & URL/title normalization
# --------------------------------------------------------------------------- #
def test_normalize_share_url_variants():
    u1 = "https://www.douyin.com/video/7300112233445566778/?previous_page=app_code_link&utm_source=copy"
    u2 = "http://m.douyin.com/share/video/7300112233445566778#top"
    u3 = "https://www.iesdouyin.com/share/video/7300112233445566778/?mid=12345"
    assert normalize_share_url(u1) == "douyin.com/video/7300112233445566778"
    assert normalize_share_url(u1) == normalize_share_url(u2) == normalize_share_url(u3)

    x1 = "https://www.xiaohongshu.com/explore/65abc123def?xsec_token=secret&xsec_source=pc_feed"
    x2 = "https://xiaohongshu.com/discovery/item/65abc123def/"
    assert normalize_share_url(x1) == normalize_share_url(x2) == "xiaohongshu.com/explore/65abc123def"

    # Short links keep case-sensitive token
    assert normalize_share_url("https://v.douyin.com/iRNBxyz/?utm_campaign=test") == "v.douyin.com/iRNBxyz"
    assert normalize_share_url("not-a-url") is None


def test_dedup_level1_exact_work_id_and_zero_field_error():
    cli_work = WorkSnapshot(
        work_id="7300112233445566778",
        platform="douyin",
        group_id="7300112233445566778",
        open_user_id="ou_123",
        title="武汉过早必吃清单：热干面配蛋酒",
        desc="早起一碗热干面 #武汉美食",
        create_time_ms=1765090123456,
        cover_url="https://cdn.example/cli_cover.jpg",
        share_url="https://www.douyin.com/video/7300112233445566778",
        play_count=None,
        digg_count=0,
        comment_count=17,
        share_count=5,
        collect_count=29,
        is_user_digged=False,
        is_collected=False,
        src="cli",
        fetched_at="2026-12-07T10:00:00Z",
    )
    # Playwright arrives with rounded/stale engagement counts & truncated title, plus play_count
    pw_work = WorkSnapshot(
        work_id="7300112233445566778",
        platform="douyin",
        title="武汉过早必吃清单...",
        create_time_ms=1765090120000,
        share_url="https://www.iesdouyin.com/share/video/7300112233445566778/?mid=9",
        play_count=18420,
        digg_count=2,       # stale/noisy compared to CLI authoritative 0
        comment_count=15,   # stale compared to CLI authoritative 17
        share_count=4,
        collect_count=20,
        src="playwright",
        fetched_at="2026-12-07T10:05:00Z",
    )

    # Order-independent merge check
    merged_ab = dedup_works([cli_work, pw_work])
    merged_ba = dedup_works([pw_work, cli_work])
    assert len(merged_ab) == len(merged_ba) == 1

    for merged in (merged_ab[0], merged_ba[0]):
        assert merged.src == "merged"
        # Zero error against CLI authoritative core fields
        assert merged.work_id == cli_work.work_id
        assert merged.title == cli_work.title
        assert merged.create_time_ms == cli_work.create_time_ms
        assert merged.digg_count == cli_work.digg_count == 0
        assert merged.comment_count == cli_work.comment_count == 17
        assert merged.share_count == cli_work.share_count == 5
        assert merged.collect_count == cli_work.collect_count == 29
        # Augmented from Playwright
        assert merged.play_count == 18420
        assert merged.field_sources["play_count"] == "playwright"
        for f in ("title", "create_time_ms", "digg_count", "comment_count", "share_count", "collect_count"):
            assert merged.field_sources[f] == "cli"


def test_dedup_level2_share_url_and_group_id():
    cli_by_url = WorkSnapshot(
        work_id="aweme_100",
        platform="douyin",
        group_id="grp_100",
        title="东湖绿道骑行",
        create_time_ms=_ms(2026, 12, 6, 9, 0),
        share_url="https://www.douyin.com/video/7399999999999999999",
        digg_count=42,
        comment_count=6,
        share_count=1,
        collect_count=3,
        src="cli",
        fetched_at="2026-12-07T10:00:00Z",
    )
    pw_by_url = WorkSnapshot(
        work_id="pw_temp_1",
        platform="douyin",
        share_url="https://www.iesdouyin.com/share/video/7399999999999999999/?utm_source=pc",
        play_count=5600,
        src="playwright",
        fetched_at="2026-12-07T10:02:00Z",
    )
    assert match_work_level(cli_by_url, pw_by_url) == 2

    cli_by_gid = WorkSnapshot(
        work_id="aweme_200",
        platform="douyin",
        group_id="7411111111111111111",
        title="长江大桥夜景",
        create_time_ms=_ms(2026, 12, 5, 20, 0),
        digg_count=88,
        comment_count=9,
        share_count=4,
        collect_count=11,
        src="cli",
        fetched_at="2026-12-07T10:00:00Z",
    )
    pw_by_gid = WorkSnapshot(
        work_id="7411111111111111111",
        platform="douyin",
        play_count=9100,
        src="playwright",
        fetched_at="2026-12-07T10:03:00Z",
    )
    assert match_work_level(cli_by_gid, pw_by_gid) == 2

    deduped, report = dedup_works_with_report([cli_by_url, pw_by_url, cli_by_gid, pw_by_gid])
    assert report.input_count == 4
    assert report.output_count == 2
    assert report.level_2_merges == 2
    assert report.merged_count == 2
    assert deduped[0].work_id == "aweme_100"
    assert deduped[0].play_count == 5600
    assert deduped[1].work_id == "aweme_200"
    assert deduped[1].play_count == 9100


def test_dedup_level3_fuzzy_title_and_date_guards():
    cli_work = WorkSnapshot(
        work_id="aweme_300",
        platform="douyin",
        title="武汉蒜鸟新品发布会现场直击全纪录！",
        create_time_ms=_ms(2026, 12, 7, 15, 20),
        digg_count=310,
        comment_count=25,
        share_count=14,
        collect_count=62,
        src="cli",
        fetched_at="2026-12-07T18:00:00Z",
    )
    # Truncated title on same UTC day -> Level 3 match
    pw_truncated = WorkSnapshot(
        work_id="pw_dom_row_1",
        platform="douyin",
        title="武汉蒜鸟新品发布会现场直击...",
        create_time_ms=_ms(2026, 12, 7, 0, 0),
        play_count=24500,
        src="playwright",
        fetched_at="2026-12-07T18:05:00Z",
    )
    assert match_work_level(cli_work, pw_truncated) == 3

    # Different date -> must NOT match
    pw_other_day = pw_truncated.model_copy(
        update={"work_id": "pw_dom_row_2", "create_time_ms": _ms(2026, 12, 6, 0, 0)}
    )
    assert match_work_level(cli_work, pw_other_day) is None

    # Different platform -> must NOT match even with identical work_id & share_url
    xhs_same_id = cli_work.model_copy(update={"platform": "xiaohongshu"})
    assert match_work_level(cli_work, xhs_same_id) is None

    # Episode number guard: 第1集 vs 第2集 on same day must NOT merge
    ep1 = WorkSnapshot(
        work_id="ep1",
        platform="douyin",
        title="武汉探店系列第1集",
        create_time_ms=_ms(2026, 12, 7, 10, 0),
        src="cli",
    )
    ep2 = WorkSnapshot(
        work_id="pw_ep2",
        platform="douyin",
        title="武汉探店系列第2集",
        create_time_ms=_ms(2026, 12, 7, 11, 0),
        play_count=500,
        src="playwright",
    )
    assert match_work_level(ep1, ep2) is None

    # Empty titles on same day must NOT merge
    empty_a = WorkSnapshot(
        work_id="e1", platform="douyin", title="", desc="", create_time_ms=_ms(2026, 12, 7), src="cli"
    )
    empty_b = WorkSnapshot(
        work_id="e2", platform="douyin", title="", desc="", create_time_ms=_ms(2026, 12, 7), src="playwright"
    )
    assert match_work_level(empty_a, empty_b) is None


def test_dedup_priority_level1_beats_level3_and_preserves_same_source():
    # Two works share nearly identical title on same day, but Playwright row 2 has exact work_id match with work 2
    w1 = WorkSnapshot(
        work_id="id_1",
        platform="douyin",
        title="蒜鸟日常vlog分享",
        create_time_ms=_ms(2026, 12, 7, 9, 0),
        digg_count=10,
        src="cli",
        fetched_at="2026-12-07T10:00:00Z",
    )
    w2 = WorkSnapshot(
        work_id="id_2",
        platform="douyin",
        title="蒜鸟日常vlog分享版",
        create_time_ms=_ms(2026, 12, 7, 10, 0),
        digg_count=20,
        src="cli",
        fetched_at="2026-12-07T10:00:00Z",
    )
    pw2 = WorkSnapshot(
        work_id="id_2",
        platform="douyin",
        title="蒜鸟日常vlog分享",  # matches w1 at Level 3, but matches w2 at Level 1!
        create_time_ms=_ms(2026, 12, 7, 10, 0),
        play_count=999,
        src="playwright",
        fetched_at="2026-12-07T10:05:00Z",
    )
    deduped, report = dedup_works_with_report([w1, w2, pw2])
    assert report.output_count == 2
    assert report.level_1_merges == 1
    assert report.level_3_merges == 0
    assert deduped[0].play_count is None
    assert deduped[1].work_id == "id_2"
    assert deduped[1].play_count == 999
    assert deduped[1].digg_count == 20

    # Same-source duplicate must NOT turn src into "merged"
    cli_old = WorkSnapshot(
        work_id="id_3",
        platform="douyin",
        title="旧标题",
        digg_count=1,
        src="cli",
        fetched_at="2026-12-07T08:00:00Z",
    )
    cli_new = WorkSnapshot(
        work_id="id_3",
        platform="douyin",
        title="新标题",
        digg_count=5,
        src="cli",
        fetched_at="2026-12-07T09:00:00Z",
    )
    same_src = dedup_works([cli_old, cli_new])
    assert len(same_src) == 1
    assert same_src[0].src == "cli"
    assert same_src[0].digg_count == 5
    assert same_src[0].title == "新标题"


def test_remerge_fresh_cli_preserves_existing_playwright_play_count(tmp_path):
    store = SnapshotStore(tmp_path)

    cli_morning = WorkSnapshot(
        work_id="w_900",
        platform="douyin",
        title="晨间更新测试",
        create_time_ms=_ms(2026, 12, 7, 8, 0),
        digg_count=50,
        comment_count=4,
        share_count=2,
        collect_count=7,
        src="cli",
        fetched_at="2026-12-07T09:00:00Z",
    )
    pw_noon = WorkSnapshot(
        work_id="pw_row_900",
        platform="douyin",
        title="晨间更新测试...",
        create_time_ms=_ms(2026, 12, 7, 8, 0),
        play_count=12345,
        digg_count=48,
        src="playwright",
        fetched_at="2026-12-07T12:00:00Z",
    )
    cli_evening = WorkSnapshot(
        work_id="w_900",
        platform="douyin",
        title="晨间更新测试",
        create_time_ms=_ms(2026, 12, 7, 8, 0),
        digg_count=88,
        comment_count=9,
        share_count=3,
        collect_count=15,
        src="cli",
        fetched_at="2026-12-07T18:00:00Z",
    )

    store.save_work_snapshots("douyin", [cli_morning], snap_date="2026-12-07", fetched_at="2026-12-07T09:00:00Z")
    store.save_work_snapshots("douyin", [pw_noon], snap_date="2026-12-07", fetched_at="2026-12-07T12:00:00Z")
    daily = store.save_work_snapshots(
        "douyin", [cli_evening], snap_date="2026-12-07", fetched_at="2026-12-07T18:00:00Z"
    )

    assert daily.count == 1
    assert daily.sources == ["merged"]
    work = daily.works[0]
    assert work.work_id == "w_900"
    assert work.digg_count == 88
    assert work.comment_count == 9
    assert work.play_count == 12345
    assert work.src == "merged"
    assert work.field_sources["digg_count"] == "cli"
    assert work.field_sources["play_count"] == "playwright"

    works_day_file = tmp_path / "works" / "douyin" / "2026-12-07.json"
    works_latest_file = tmp_path / "works" / "douyin" / "latest.json"
    assert works_day_file.is_file()
    assert works_latest_file.is_file()
    assert not works_day_file.read_bytes().startswith(b"\xef\xbb\xbf")
    parsed_json = json.loads(works_latest_file.read_text(encoding="utf-8"))
    assert parsed_json["works"][0]["play_count"] == 12345
    assert store.list_work_snapshot_dates("douyin") == ["2026-12-07"]


def test_normalize_title_and_merge_errors():
    assert normalize_title("  Hello，World！！ #话题 ... ") == "helloworld话题"
    w_dy = WorkSnapshot(work_id="1", platform="douyin", src="cli")
    w_xhs = WorkSnapshot(work_id="1", platform="xiaohongshu", src="playwright")
    with pytest.raises(ValueError):
        merge_work_snapshots(w_dy, w_xhs)

    a1 = AccountSnapshot(platform="douyin", account_id="a1", date="2026-12-07", src="cli")
    a2 = AccountSnapshot(platform="douyin", account_id="a1", date="2026-12-08", src="playwright")
    with pytest.raises(ValueError):
        merge_account_snapshots(a1, a2)
