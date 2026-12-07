"""Three-level deduplication and CLI/Playwright merge logic for snapshots."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit

from easel.snapshots.schema import (
    ACCOUNT_PROVENANCE_FIELDS,
    CLI_AUTHORITATIVE_WORK_FIELDS,
    WORK_PROVENANCE_FIELDS,
    AccountSnapshot,
    DataSource,
    FieldSource,
    WorkSnapshot,
    parse_iso_datetime,
)

_TRACKING_QUERY_KEYS = frozenset(
    {
        "from",
        "from_ssr",
        "mid",
        "iid",
        "did",
        "u_code",
        "timestamp",
        "app",
        "share_app_name",
        "previous_page",
        "enter_from",
        "refer",
        "source",
        "sec_uid",
        "xsec_token",
        "xsec_source",
        "xhsshare",
        "appuid",
    }
)

_DOUYIN_ITEM_RE = re.compile(r"^/(?:share/)?(video|note)/([A-Za-z0-9_-]+)$")
_XHS_ITEM_RE = re.compile(r"^/(?:explore|discovery/item)/([A-Za-z0-9_-]+)$")
_WORK_STRING_FIELDS = frozenset(
    {
        "work_id",
        "group_id",
        "open_user_id",
        "account_id",
        "title",
        "desc",
        "caption",
        "cover_url",
        "share_url",
    }
)
_CLI_PRIORITY: dict[FieldSource, int] = {"cli": 3, "merged": 2, "playwright": 1}
_PW_PRIORITY: dict[FieldSource, int] = {"playwright": 3, "merged": 2, "cli": 1}


@dataclass(frozen=True)
class DedupReport:
    """Summary counters produced while deduplicating a batch of work snapshots."""

    input_count: int
    output_count: int
    level_1_merges: int = 0
    level_2_merges: int = 0
    level_3_merges: int = 0
    merged_count: int = 0


def normalize_share_url(url: str | None) -> str | None:
    """Normalize a work share URL by stripping scheme, tracking query params, and host aliases."""
    if not url or not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None

    host = parts.hostname.lower()
    if host.startswith("www."):
        host = host[4:]

    path = parts.path.rstrip("/") or "/"
    if host in ("douyin.com", "m.douyin.com", "iesdouyin.com"):
        match = _DOUYIN_ITEM_RE.match(path)
        if match:
            return f"douyin.com/{match.group(1)}/{match.group(2)}"
    elif host in ("xiaohongshu.com", "xhslink.com"):
        match = _XHS_ITEM_RE.match(path)
        if match:
            return f"xiaohongshu.com/explore/{match.group(1)}"

    kept_query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_QUERY_KEYS and not k.lower().startswith("utm_")
    ]
    kept_query.sort()
    query_str = f"?{urlencode(kept_query)}" if kept_query else ""
    clean_path = "" if path == "/" else path
    return f"{host}{clean_path}{query_str}"


def normalize_title(text: str | None) -> str:
    """Normalize a work title/caption for fuzzy Level 3 matching."""
    if not text or not isinstance(text, str):
        return ""
    nfkc = unicodedata.normalize("NFKC", text).casefold().strip()
    nfkc = re.sub(r"(?:\.\.\.|…)+$", "", nfkc)
    return re.sub(r"[\s\W_]+", "", nfkc, flags=re.UNICODE)


def create_day_from_ms(
    create_time_ms: int | None,
    *,
    tz: timezone = timezone.utc,
) -> str | None:
    """Convert epoch milliseconds to YYYY-MM-DD in the given timezone."""
    if create_time_ms is None:
        return None
    return datetime.fromtimestamp(create_time_ms / 1000.0, tz=tz).date().isoformat()


def _titles_fuzzy_match(raw_a: str, raw_b: str) -> bool:
    norm_a = normalize_title(raw_a)
    norm_b = normalize_title(raw_b)
    if len(norm_a) < 2 or len(norm_b) < 2:
        return False
    if norm_a == norm_b:
        return True

    digits_a = re.findall(r"\d+", norm_a)
    digits_b = re.findall(r"\d+", norm_b)
    if digits_a and digits_b and digits_a != digits_b:
        return False

    has_ellipsis = any(
        (s or "").strip().endswith(("...", "…")) for s in (raw_a, raw_b)
    )
    if has_ellipsis and min(len(norm_a), len(norm_b)) >= 6:
        if norm_a.startswith(norm_b) or norm_b.startswith(norm_a):
            return True

    if min(len(norm_a), len(norm_b)) < 4:
        return False
    return SequenceMatcher(None, norm_a, norm_b).ratio() >= 0.85


def _has_conflicting_cli_ids(a: WorkSnapshot, b: WorkSnapshot) -> bool:
    return (
        a.work_id != b.work_id
        and _effective_source(a, "work_id") == "cli"
        and _effective_source(b, "work_id") == "cli"
    )


def _level2_match(a: WorkSnapshot, b: WorkSnapshot) -> bool:
    if _has_conflicting_cli_ids(a, b):
        return False
    url_a = normalize_share_url(a.share_url)
    url_b = normalize_share_url(b.share_url)
    if url_a and url_b and url_a == url_b:
        return True

    gid_a = (a.group_id or "").strip()
    gid_b = (b.group_id or "").strip()
    if gid_a and gid_b and gid_a == gid_b:
        return True
    if gid_a and gid_a == b.work_id:
        return True
    if gid_b and gid_b == a.work_id:
        return True
    return False


def _level3_match(
    a: WorkSnapshot,
    b: WorkSnapshot,
    *,
    tz: timezone = timezone.utc,
) -> bool:
    if _has_conflicting_cli_ids(a, b):
        return False
    day_a = create_day_from_ms(a.create_time_ms, tz=tz)
    day_b = create_day_from_ms(b.create_time_ms, tz=tz)
    if not day_a or not day_b or day_a != day_b:
        return False
    text_a = a.title.strip() or a.desc.strip()
    text_b = b.title.strip() or b.desc.strip()
    return _titles_fuzzy_match(text_a, text_b)


def match_work_level(
    a: WorkSnapshot,
    b: WorkSnapshot,
    *,
    tz: timezone = timezone.utc,
) -> int | None:
    """Return the deduplication match level (1, 2, or 3) between two works, or None."""
    if a.platform != b.platform:
        return None
    if a.work_id == b.work_id:
        return 1
    if _level2_match(a, b):
        return 2
    if _level3_match(a, b, tz=tz):
        return 3
    return None


def _is_present(field_name: str, value: Any) -> bool:
    if value is None:
        return False
    if field_name in _WORK_STRING_FIELDS or field_name == "nickname":
        return isinstance(value, str) and value.strip() != ""
    return True


def _effective_source(snapshot: AccountSnapshot | WorkSnapshot, field_name: str) -> FieldSource:
    return snapshot.field_sources.get(field_name, snapshot.src)


def _pick_field(
    primary: AccountSnapshot | WorkSnapshot,
    secondary: AccountSnapshot | WorkSnapshot,
    field_name: str,
    priority_map: dict[FieldSource, int],
    *,
    prefer_secondary_on_tie: bool = True,
) -> tuple[Any, FieldSource | None]:
    val_a = getattr(primary, field_name)
    val_b = getattr(secondary, field_name)
    has_a = _is_present(field_name, val_a)
    has_b = _is_present(field_name, val_b)

    if not has_a and not has_b:
        return (val_a if val_a is not None else val_b), None
    if has_a and not has_b:
        return val_a, _effective_source(primary, field_name)
    if has_b and not has_a:
        return val_b, _effective_source(secondary, field_name)

    src_a = _effective_source(primary, field_name)
    src_b = _effective_source(secondary, field_name)
    prio_a = priority_map[src_a]
    prio_b = priority_map[src_b]
    if prio_a != prio_b:
        return (val_a, src_a) if prio_a > prio_b else (val_b, src_b)

    ts_a = parse_iso_datetime(primary.fetched_at)
    ts_b = parse_iso_datetime(secondary.fetched_at)
    if ts_b > ts_a:
        return val_b, src_b
    if ts_a > ts_b:
        return val_a, src_a
    return (val_b, src_b) if prefer_secondary_on_tie else (val_a, src_a)


def _combined_source(
    src_a: DataSource,
    src_b: DataSource,
    field_sources: dict[str, FieldSource],
) -> DataSource:
    observed: set[DataSource] = {src_a, src_b, *field_sources.values()}
    if "merged" in observed or ("cli" in observed and "playwright" in observed):
        return "merged"
    if observed == {"cli"}:
        return "cli"
    if observed == {"playwright"}:
        return "playwright"
    return "merged"


def merge_work_snapshots(primary: WorkSnapshot, secondary: WorkSnapshot) -> WorkSnapshot:
    """Merge two matching WorkSnapshot records while preserving CLI authoritative fields."""
    if primary.platform != secondary.platform:
        raise ValueError(
            f"cannot merge works across platforms: {primary.platform!r} vs {secondary.platform!r}"
        )

    merged_fields: dict[str, Any] = {
        "version": max(primary.version, secondary.version),
        "platform": primary.platform,
    }
    field_sources: dict[str, FieldSource] = {}

    for field_name in WORK_PROVENANCE_FIELDS:
        priority_map = (
            _CLI_PRIORITY if field_name in CLI_AUTHORITATIVE_WORK_FIELDS else _PW_PRIORITY
        )
        value, source = _pick_field(primary, secondary, field_name, priority_map)
        merged_fields[field_name] = value
        if source is not None:
            field_sources[field_name] = source

    ts_a = parse_iso_datetime(primary.fetched_at)
    ts_b = parse_iso_datetime(secondary.fetched_at)
    merged_fields["fetched_at"] = (
        secondary.fetched_at if ts_b >= ts_a else primary.fetched_at
    )
    merged_fields["field_sources"] = field_sources
    merged_fields["src"] = _combined_source(primary.src, secondary.src, field_sources)
    return WorkSnapshot(**merged_fields)


def merge_account_snapshots(primary: AccountSnapshot, secondary: AccountSnapshot) -> AccountSnapshot:
    """Merge two AccountSnapshot records for the same account and date."""
    if primary.platform != secondary.platform or primary.account_id != secondary.account_id:
        raise ValueError("cannot merge snapshots for different accounts")
    if primary.date != secondary.date:
        raise ValueError("cannot merge account snapshots from different dates")

    merged_fields: dict[str, Any] = {
        "version": max(primary.version, secondary.version),
        "platform": primary.platform,
        "account_id": primary.account_id,
        "date": primary.date,
    }
    field_sources: dict[str, FieldSource] = {}

    # CLI is authoritative for works_count when provided; Playwright owns profile/follower counts.
    for field_name in ACCOUNT_PROVENANCE_FIELDS:
        priority_map = _CLI_PRIORITY if field_name == "works_count" else _PW_PRIORITY
        value, source = _pick_field(primary, secondary, field_name, priority_map)
        merged_fields[field_name] = value
        if source is not None:
            field_sources[field_name] = source

    ts_a = parse_iso_datetime(primary.fetched_at)
    ts_b = parse_iso_datetime(secondary.fetched_at)
    newer = secondary if ts_b >= ts_a else primary
    merged_fields["fetched_at"] = newer.fetched_at
    merged_fields["followers_delta_7d"] = newer.followers_delta_7d
    merged_fields["following_delta_7d"] = newer.following_delta_7d
    merged_fields["total_likes_delta_7d"] = newer.total_likes_delta_7d
    merged_fields["works_count_delta_7d"] = newer.works_count_delta_7d
    merged_fields["delta_7d_baseline_date"] = newer.delta_7d_baseline_date
    merged_fields["field_sources"] = field_sources
    merged_fields["src"] = _combined_source(primary.src, secondary.src, field_sources)
    return AccountSnapshot(**merged_fields)


def _find_match_index(
    existing: list[WorkSnapshot],
    candidate: WorkSnapshot,
    *,
    tz: timezone = timezone.utc,
) -> tuple[int, int] | None:
    """Search existing items strictly in Level 1 -> Level 2 -> Level 3 priority order."""
    for idx, item in enumerate(existing):
        if item.platform == candidate.platform and item.work_id == candidate.work_id:
            return idx, 1
    for idx, item in enumerate(existing):
        if item.platform == candidate.platform and _level2_match(item, candidate):
            return idx, 2
    for idx, item in enumerate(existing):
        if item.platform == candidate.platform and _level3_match(item, candidate, tz=tz):
            return idx, 3
    return None


def dedup_works_with_report(
    works: Sequence[WorkSnapshot],
    *,
    tz: timezone = timezone.utc,
) -> tuple[list[WorkSnapshot], DedupReport]:
    """Deduplicate works across levels 1-3 and return `(deduped_works, DedupReport)`."""
    results: list[WorkSnapshot] = []
    level_counts = {1: 0, 2: 0, 3: 0}

    for work in works:
        found = _find_match_index(results, work, tz=tz)
        if found is None:
            results.append(work)
            continue
        idx, level = found
        level_counts[level] += 1
        results[idx] = merge_work_snapshots(results[idx], work)

    report = DedupReport(
        input_count=len(works),
        output_count=len(results),
        level_1_merges=level_counts[1],
        level_2_merges=level_counts[2],
        level_3_merges=level_counts[3],
        merged_count=sum(1 for item in results if item.src == "merged"),
    )
    return results, report


def dedup_works(
    works: Sequence[WorkSnapshot],
    *,
    tz: timezone = timezone.utc,
) -> list[WorkSnapshot]:
    """Deduplicate works across levels 1-3, preserving CLI authoritative fields."""
    deduped, _ = dedup_works_with_report(works, tz=tz)
    return deduped
