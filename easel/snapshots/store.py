"""Daily snapshot persistence and strict 7-day delta calculation."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

from easel.snapshots.dedup import dedup_works, merge_account_snapshots
from easel.snapshots.schema import (
    AccountSnapshot,
    WorkSnapshot,
    WorksDailySnapshot,
    normalize_date_str,
    parse_iso_datetime,
    utc_now_iso,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "outputs" / "_data"
_DATE_FILE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
_DELTA_METRICS = ("followers", "following", "total_likes", "works_count")


def _safe_segment(value: str, label: str) -> str:
    cleaned = re.sub(r"[\\/\x00]", "_", (value or "").strip())
    if not cleaned or cleaned in {".", ".."} or ".." in cleaned:
        raise ValueError(f"invalid {label}: {value!r}")
    return cleaned


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _compute_metric_delta(current: int | None, baseline: int | None) -> int | None:
    if current is None or baseline is None:
        return None
    return current - baseline


class SnapshotStore:
    """File-backed daily snapshot repository rooted at `outputs/_data`."""

    def __init__(self, base_dir: Path | str | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else DEFAULT_DATA_DIR

    def account_dir(self, platform: str, account_id: str) -> Path:
        """Return directory `accounts/<platform>/<account_id>`."""
        safe_platform = _safe_segment(platform.lower(), "platform")
        safe_account = _safe_segment(account_id, "account_id")
        return self.base_dir / "accounts" / safe_platform / safe_account

    def works_dir(self, platform: str) -> Path:
        """Return directory `works/<platform>`."""
        safe_platform = _safe_segment(platform.lower(), "platform")
        return self.base_dir / "works" / safe_platform

    def load_account_snapshot(
        self,
        platform: str,
        account_id: str,
        snap_date: str | date | None = None,
    ) -> AccountSnapshot | None:
        """Load an account snapshot for a specific YYYY-MM-DD date or `latest.json`."""
        directory = self.account_dir(platform, account_id)
        filename = "latest.json" if snap_date is None else f"{normalize_date_str(snap_date)}.json"
        raw = _read_json(directory / filename)
        return AccountSnapshot.model_validate(raw) if raw is not None else None

    def list_account_snapshots(
        self,
        platform: str,
        account_id: str,
        *,
        since: str | date | None = None,
        until: str | date | None = None,
    ) -> list[AccountSnapshot]:
        """List persisted daily account snapshots in ascending date order without interpolation."""
        directory = self.account_dir(platform, account_id)
        if not directory.is_dir():
            return []
        since_str = normalize_date_str(since) if since is not None else None
        until_str = normalize_date_str(until) if until is not None else None

        snapshots: list[AccountSnapshot] = []
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if not entry.is_file() or not _DATE_FILE_RE.match(entry.name):
                continue
            day_str = entry.stem
            if since_str and day_str < since_str:
                continue
            if until_str and day_str > until_str:
                continue
            raw = _read_json(entry)
            if raw is not None:
                snapshots.append(AccountSnapshot.model_validate(raw))
        return snapshots

    def compute_account_7d_deltas(self, snapshot: AccountSnapshot) -> AccountSnapshot:
        """Compute 7-day deltas strictly against `date - 7 days`, never interpolating or faking 0."""
        target_day = date.fromisoformat(snapshot.date)
        baseline_day = (target_day - timedelta(days=7)).isoformat()
        baseline = self.load_account_snapshot(snapshot.platform, snapshot.account_id, baseline_day)

        if baseline is None:
            return snapshot.model_copy(
                update={
                    "followers_delta_7d": None,
                    "following_delta_7d": None,
                    "total_likes_delta_7d": None,
                    "works_count_delta_7d": None,
                    "delta_7d_baseline_date": None,
                }
            )

        updates: dict[str, Any] = {"delta_7d_baseline_date": baseline.date}
        for metric in _DELTA_METRICS:
            updates[f"{metric}_delta_7d"] = _compute_metric_delta(
                getattr(snapshot, metric),
                getattr(baseline, metric),
            )
        return snapshot.model_copy(update=updates)

    def save_account_snapshot(
        self,
        snapshot: AccountSnapshot,
        *,
        compute_deltas: bool = True,
        merge_existing: bool = False,
    ) -> AccountSnapshot:
        """Persist `YYYY-MM-DD.json` and update `latest.json` when this is the newest date."""
        directory = self.account_dir(snapshot.platform, snapshot.account_id)
        current = snapshot
        if merge_existing:
            existing = self.load_account_snapshot(
                snapshot.platform, snapshot.account_id, snapshot.date
            )
            if existing is not None:
                current = merge_account_snapshots(existing, current)

        if compute_deltas:
            current = self.compute_account_7d_deltas(current)

        payload = current.model_dump(mode="json")
        _atomic_write_json(directory / f"{current.date}.json", payload)

        latest = self.load_account_snapshot(current.platform, current.account_id)
        if latest is None or current.date >= latest.date:
            _atomic_write_json(directory / "latest.json", payload)
        return current

    def load_work_snapshots(
        self,
        platform: str,
        snap_date: str | date | None = None,
    ) -> WorksDailySnapshot | None:
        """Load daily work snapshots for a platform (`YYYY-MM-DD.json` or `latest.json`)."""
        directory = self.works_dir(platform)
        filename = "latest.json" if snap_date is None else f"{normalize_date_str(snap_date)}.json"
        raw = _read_json(directory / filename)
        return WorksDailySnapshot.model_validate(raw) if raw is not None else None

    def list_work_snapshot_dates(self, platform: str) -> list[str]:
        """List persisted daily work snapshot dates for a platform in ascending order."""
        directory = self.works_dir(platform)
        if not directory.is_dir():
            return []
        return [
            entry.stem
            for entry in sorted(directory.iterdir(), key=lambda p: p.name)
            if entry.is_file() and _DATE_FILE_RE.match(entry.name)
        ]

    def save_work_snapshots(
        self,
        platform: str,
        works: Sequence[WorkSnapshot],
        *,
        snap_date: str | date | None = None,
        merge_existing: bool = True,
        fetched_at: str | None = None,
    ) -> WorksDailySnapshot:
        """Deduplicate and persist daily work snapshots to `YYYY-MM-DD.json` and `latest.json`."""
        norm_platform = _safe_segment(platform.lower(), "platform")
        for work in works:
            if work.platform != norm_platform:
                raise ValueError(
                    f"work platform {work.platform!r} does not match target platform {norm_platform!r}"
                )

        ts = fetched_at or utc_now_iso()
        day_str = (
            normalize_date_str(snap_date)
            if snap_date is not None
            else parse_iso_datetime(ts).astimezone(timezone.utc).date().isoformat()
        )

        combined: list[WorkSnapshot] = []
        if merge_existing:
            existing = self.load_work_snapshots(norm_platform, day_str)
            if existing is not None:
                combined.extend(existing.works)
        combined.extend(works)

        deduped = dedup_works(combined)
        daily = WorksDailySnapshot(
            platform=norm_platform,
            date=day_str,
            fetched_at=ts,
            works=deduped,
        )
        payload = daily.model_dump(mode="json")

        directory = self.works_dir(norm_platform)
        _atomic_write_json(directory / f"{day_str}.json", payload)

        latest = self.load_work_snapshots(norm_platform)
        if latest is None or day_str >= latest.date:
            _atomic_write_json(directory / "latest.json", payload)
        return daily
