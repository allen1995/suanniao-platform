"""Filesystem persistence under outputs/_leads/<profile>/ (UTF-8 without BOM)."""
from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any

from .models import (
    DEFAULT_ANTICRAWL_POLICY,
    BusinessProfile,
    ChannelPolicyConfig,
    EgoConfig,
    ScoredLead,
    local_today_str,
    utc_now_iso,
    validate_profile_id,
)

_RUN_ID_RE_SAFE = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")


def _validate_run_id(run_id: str) -> str:
    cleaned = (run_id or "").strip()
    if not cleaned or len(cleaned) > 80 or not all(ch in _RUN_ID_RE_SAFE for ch in cleaned):
        raise ValueError(f"非法运行 ID: {run_id!r}")
    return cleaned


class LeadStorage:
    """Thread-safe profile-scoped storage under `outputs/_leads/<profile>/`."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._lock = threading.RLock()

    def _write_text_atomic(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)

    def _write_json_atomic(self, path: Path, data: Any) -> None:
        self._write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")

    def _read_json(self, path: Path, default: Any) -> Any:
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return default

    def profile_dir(self, profile_id: str) -> Path:
        pid = validate_profile_id(profile_id)
        return self.root / pid

    def ensure_profile(self, profile_id: str = "default") -> Path:
        """Ensure all required subdirectories and baseline files exist for a profile."""
        pid = validate_profile_id(profile_id)
        with self._lock:
            pdir = self.profile_dir(pid)
            (pdir / "runs" / "raw").mkdir(parents=True, exist_ok=True)
            (pdir / "runs" / "batches").mkdir(parents=True, exist_ok=True)
            (pdir / "runs" / "scored").mkdir(parents=True, exist_ok=True)

            profile_path = pdir / "profile.json"
            if not profile_path.is_file():
                default_profile = BusinessProfile(profile_id=pid, updated_at=utc_now_iso())
                self._write_json_atomic(profile_path, default_profile.model_dump())

            ego_path = pdir / "ego.json"
            if not ego_path.is_file():
                default_ego = EgoConfig(updated_at=utc_now_iso())
                self._write_json_atomic(ego_path, default_ego.model_dump())

            channels_path = pdir / "channels.json"
            if not channels_path.is_file():
                default_channels = ChannelPolicyConfig(updated_at=utc_now_iso())
                self._write_json_atomic(channels_path, default_channels.model_dump())

            policy_path = pdir / "anticrawl_policy.json"
            if not policy_path.is_file():
                self._write_json_atomic(policy_path, DEFAULT_ANTICRAWL_POLICY)

            risk_path = pdir / "risk_state.json"
            if not risk_path.is_file():
                self._write_json_atomic(risk_path, self._empty_risk_state())

            queue_path = pdir / "queue.jsonl"
            if not queue_path.is_file():
                self._write_text_atomic(queue_path, "")

            return pdir

    @staticmethod
    def _empty_risk_state() -> dict[str, Any]:
        return {
            "date": local_today_str(),
            "today_crawled": 0,
            "today_replied": 0,
            "by_platform": {},
            "cooldowns": {},
            "updated_at": utc_now_iso(),
        }

    def get_active_profile_id(self) -> str:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            active_file = self.root / "_active.json"
            data = self._read_json(active_file, {})
            pid = str(data.get("active_profile") or "").strip() if isinstance(data, dict) else ""
            if pid:
                try:
                    pid = validate_profile_id(pid)
                    self.ensure_profile(pid)
                    return pid
                except ValueError:
                    pass
            self.ensure_profile("default")
            self._write_json_atomic(active_file, {"active_profile": "default", "updated_at": utc_now_iso()})
            return "default"

    def set_active_profile_id(self, profile_id: str) -> str:
        pid = validate_profile_id(profile_id)
        with self._lock:
            self.ensure_profile(pid)
            self._write_json_atomic(
                self.root / "_active.json",
                {"active_profile": pid, "updated_at": utc_now_iso()},
            )
            return pid

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            active_id = self.get_active_profile_id()
            items: list[dict[str, Any]] = []
            for entry in sorted(self.root.iterdir()):
                if not entry.is_dir() or entry.name.startswith(("_", ".")):
                    continue
                try:
                    pid = validate_profile_id(entry.name)
                except ValueError:
                    continue
                prof = self.read_profile(pid)
                items.append({
                    "profile_id": pid,
                    "name": prof.name,
                    "what": prof.what,
                    "region": prof.region,
                    "active": pid == active_id,
                    "updated_at": prof.updated_at,
                })
            return items

    def read_profile(self, profile_id: str | None = None) -> BusinessProfile:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        pdir = self.ensure_profile(pid)
        raw = self._read_json(pdir / "profile.json", {})
        if not isinstance(raw, dict):
            raw = {}
        raw["profile_id"] = pid
        return BusinessProfile.model_validate(raw)

    def write_profile(self, profile: BusinessProfile) -> BusinessProfile:
        pid = validate_profile_id(profile.profile_id)
        with self._lock:
            pdir = self.ensure_profile(pid)
            updated = profile.model_copy(update={"profile_id": pid, "updated_at": utc_now_iso()})
            self._write_json_atomic(pdir / "profile.json", updated.model_dump())
            return updated

    def read_ego(self, profile_id: str | None = None) -> EgoConfig:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        pdir = self.ensure_profile(pid)
        raw = self._read_json(pdir / "ego.json", {})
        if not isinstance(raw, dict):
            raw = {}
        return EgoConfig.model_validate(raw)

    def write_ego(self, ego: EgoConfig, profile_id: str | None = None) -> EgoConfig:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        with self._lock:
            pdir = self.ensure_profile(pid)
            updated = ego.model_copy(update={"updated_at": utc_now_iso()})
            self._write_json_atomic(pdir / "ego.json", updated.model_dump())
            return updated

    def read_channels(self, profile_id: str | None = None) -> ChannelPolicyConfig:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        pdir = self.ensure_profile(pid)
        raw = self._read_json(pdir / "channels.json", {})
        if not isinstance(raw, dict):
            raw = {}
        return ChannelPolicyConfig.model_validate(raw)

    def write_channels(self, cfg: ChannelPolicyConfig, profile_id: str | None = None) -> ChannelPolicyConfig:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        with self._lock:
            pdir = self.ensure_profile(pid)
            updated = cfg.model_copy(update={"updated_at": utc_now_iso()})
            self._write_json_atomic(pdir / "channels.json", updated.model_dump())
            return updated

    def read_anticrawl_policy(self, profile_id: str | None = None) -> dict[str, Any]:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        pdir = self.ensure_profile(pid)
        raw = self._read_json(pdir / "anticrawl_policy.json", DEFAULT_ANTICRAWL_POLICY)
        return raw if isinstance(raw, dict) else dict(DEFAULT_ANTICRAWL_POLICY)

    def read_risk_state(self, profile_id: str | None = None) -> dict[str, Any]:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        pdir = self.ensure_profile(pid)
        raw = self._read_json(pdir / "risk_state.json", self._empty_risk_state())
        if not isinstance(raw, dict):
            return self._empty_risk_state()
        return raw

    def write_risk_state(self, state: dict[str, Any], profile_id: str | None = None) -> dict[str, Any]:
        pid = validate_profile_id(profile_id) if profile_id else self.get_active_profile_id()
        with self._lock:
            pdir = self.ensure_profile(pid)
            payload = dict(state)
            payload["updated_at"] = utc_now_iso()
            self._write_json_atomic(pdir / "risk_state.json", payload)
            return payload

    # ---- Runs: raw / batches / scored ----

    def write_raw_run(self, profile_id: str, run_id: str, records: list[dict[str, Any]]) -> Path:
        pid = validate_profile_id(profile_id)
        rid = _validate_run_id(run_id)
        with self._lock:
            pdir = self.ensure_profile(pid)
            path = pdir / "runs" / "raw" / f"{rid}.jsonl"
            lines = [json.dumps(rec, ensure_ascii=False) for rec in records]
            self._write_text_atomic(path, "\n".join(lines) + ("\n" if lines else ""))
            return path

    def read_raw_run(self, profile_id: str, run_id: str) -> list[dict[str, Any]]:
        pid = validate_profile_id(profile_id)
        rid = _validate_run_id(run_id)
        pdir = self.ensure_profile(pid)
        path = pdir / "runs" / "raw" / f"{rid}.jsonl"
        if not path.is_file():
            return []
        records: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    records.append(obj)
            except json.JSONDecodeError:
                continue
        return records

    def write_batch_run(self, profile_id: str, run_id: str, batch: dict[str, Any]) -> Path:
        pid = validate_profile_id(profile_id)
        rid = _validate_run_id(run_id)
        with self._lock:
            pdir = self.ensure_profile(pid)
            path = pdir / "runs" / "batches" / f"{rid}.json"
            self._write_json_atomic(path, batch)
            return path

    def read_batch_run(self, profile_id: str, run_id: str) -> dict[str, Any] | None:
        pid = validate_profile_id(profile_id)
        rid = _validate_run_id(run_id)
        pdir = self.ensure_profile(pid)
        path = pdir / "runs" / "batches" / f"{rid}.json"
        data = self._read_json(path, None)
        return data if isinstance(data, dict) else None

    def list_batch_runs(self, profile_id: str, limit: int = 20) -> list[dict[str, Any]]:
        pid = validate_profile_id(profile_id)
        pdir = self.ensure_profile(pid)
        batches_dir = pdir / "runs" / "batches"
        items: list[dict[str, Any]] = []
        for f in batches_dir.glob("*.json"):
            data = self._read_json(f, None)
            if isinstance(data, dict):
                items.append(data)
        items.sort(key=lambda x: str(x.get("started_at") or ""), reverse=True)
        return items[: max(1, min(limit, 200))]

    def write_scored_run(self, profile_id: str, run_id: str, leads: list[ScoredLead]) -> Path:
        pid = validate_profile_id(profile_id)
        rid = _validate_run_id(run_id)
        with self._lock:
            pdir = self.ensure_profile(pid)
            path = pdir / "runs" / "scored" / f"{rid}.json"
            payload = {
                "run_id": rid,
                "profile_id": pid,
                "count": len(leads),
                "scored_at": utc_now_iso(),
                "items": [lead.model_dump() for lead in leads],
            }
            self._write_json_atomic(path, payload)
            return path

    def read_scored_run(self, profile_id: str, run_id: str) -> list[ScoredLead]:
        pid = validate_profile_id(profile_id)
        rid = _validate_run_id(run_id)
        pdir = self.ensure_profile(pid)
        path = pdir / "runs" / "scored" / f"{rid}.json"
        data = self._read_json(path, None)
        if not isinstance(data, dict):
            return []
        raw_items = data.get("items") or []
        out: list[ScoredLead] = []
        for item in raw_items:
            try:
                out.append(ScoredLead.model_validate(item))
            except Exception:
                continue
        return out

    def list_all_scored_leads(self, profile_id: str, run_id: str | None = None) -> list[ScoredLead]:
        pid = validate_profile_id(profile_id)
        if run_id:
            return self.read_scored_run(pid, run_id)
        pdir = self.ensure_profile(pid)
        scored_dir = pdir / "runs" / "scored"
        files = sorted(scored_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        seen_ids: set[str] = set()
        merged: list[ScoredLead] = []
        for file in files:
            data = self._read_json(file, None)
            if not isinstance(data, dict):
                continue
            for raw in data.get("items") or []:
                try:
                    lead = ScoredLead.model_validate(raw)
                except Exception:
                    continue
                if lead.lead_id not in seen_ids:
                    seen_ids.add(lead.lead_id)
                    merged.append(lead)
        return merged

    # ---- Queue JSONL ----

    def read_queue_lines(self, profile_id: str) -> list[dict[str, Any]]:
        pid = validate_profile_id(profile_id)
        with self._lock:
            pdir = self.ensure_profile(pid)
            path = pdir / "queue.jsonl"
            if not path.is_file():
                return []
            items: list[dict[str, Any]] = []
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        items.append(obj)
                except json.JSONDecodeError:
                    continue
            return items

    def write_queue_lines(self, profile_id: str, items: list[dict[str, Any]]) -> None:
        pid = validate_profile_id(profile_id)
        with self._lock:
            pdir = self.ensure_profile(pid)
            path = pdir / "queue.jsonl"
            lines = [json.dumps(item, ensure_ascii=False) for item in items]
            self._write_text_atomic(path, "\n".join(lines) + ("\n" if lines else ""))
