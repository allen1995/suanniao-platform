"""JSONL-backed reply queue CRUD with explicit confirmation gate."""
from __future__ import annotations

import threading
import uuid
from typing import Any

from .models import BusinessProfile, QueueItem, QueueStatus, ScoredLead, TONES, ToneName, utc_now_iso
from .reply import ConfirmationRequiredError, generate_draft
from .storage import LeadStorage


class QueueDB:
    """Manages `outputs/_leads/<profile>/queue.jsonl`."""

    def __init__(self, storage: LeadStorage) -> None:
        self.storage = storage
        self._lock = threading.RLock()

    def _load_all(self, profile_id: str) -> list[QueueItem]:
        rows = self.storage.read_queue_lines(profile_id)
        out: list[QueueItem] = []
        for row in rows:
            try:
                out.append(QueueItem.model_validate(row))
            except Exception:
                continue
        return out

    def _save_all(self, profile_id: str, items: list[QueueItem]) -> None:
        self.storage.write_queue_lines(profile_id, [item.model_dump() for item in items])

    def list_items(
        self,
        profile_id: str,
        status: QueueStatus | None = None,
        platform: str | None = None,
    ) -> list[QueueItem]:
        with self._lock:
            items = self._load_all(profile_id)
        if status:
            items = [it for it in items if it.status == status]
        if platform:
            items = [it for it in items if it.platform == platform]
        items.sort(key=lambda it: it.created_at, reverse=True)
        return items

    def get_item(self, profile_id: str, item_id: str) -> QueueItem | None:
        with self._lock:
            for it in self._load_all(profile_id):
                if it.id == item_id:
                    return it
        return None

    def add_item(
        self,
        profile_id: str,
        lead: ScoredLead | dict[str, Any],
        profile: BusinessProfile,
        tone: ToneName = "friendly",
        draft: str | None = None,
        confirm: bool = False,
    ) -> QueueItem:
        """Add a lead to the reply queue after explicit confirmation (`confirm=True`)."""
        if confirm is not True:
            raise ConfirmationRequiredError("加入待联系队列需要显式二次确认（confirm=true / --yes）")
        if tone not in TONES:
            raise ValueError(f"不支持的语气档位: {tone!r}")

        lead_id = lead.lead_id if isinstance(lead, ScoredLead) else str(lead.get("lead_id") or "")
        platform = lead.platform if isinstance(lead, ScoredLead) else str(lead.get("platform") or "")
        if not lead_id or not platform:
            raise ValueError("线索缺少 lead_id 或 platform")

        author = lead.author if isinstance(lead, ScoredLead) else str(lead.get("author") or "")
        post_title = lead.post_title if isinstance(lead, ScoredLead) else str(lead.get("post_title") or "")
        post_url = lead.post_url if isinstance(lead, ScoredLead) else str(lead.get("post_url") or "")
        comment = lead.comment if isinstance(lead, ScoredLead) else str(lead.get("comment") or "")
        score_val = lead.total_score if isinstance(lead, ScoredLead) else int(lead.get("total_score") or lead.get("score") or 0)

        resolved_draft = (draft or "").strip() or generate_draft(lead, profile, tone)
        now = utc_now_iso()

        with self._lock:
            items = self._load_all(profile_id)
            for idx, existing in enumerate(items):
                if existing.lead_id == lead_id and existing.status in ("pending", "approved"):
                    updated = existing.model_copy(update={
                        "tone": tone,
                        "draft": resolved_draft,
                        "confirmed": True,
                        "confirmed_at": existing.confirmed_at or now,
                        "updated_at": now,
                    })
                    items[idx] = updated
                    self._save_all(profile_id, items)
                    return updated

            item = QueueItem(
                id=f"q-{uuid.uuid4().hex[:10]}",
                lead_id=lead_id,
                platform=platform,
                author=author,
                post_title=post_title,
                post_url=post_url,
                comment=comment,
                score=score_val,
                tone=tone,
                draft=resolved_draft,
                status="pending",
                confirmed=True,
                confirmed_at=now,
                created_at=now,
                updated_at=now,
            )
            items.insert(0, item)
            self._save_all(profile_id, items)
            return item

    def update_item(
        self,
        profile_id: str,
        item_id: str,
        tone: ToneName | None = None,
        draft: str | None = None,
        status: QueueStatus | None = None,
        profile: BusinessProfile | None = None,
    ) -> QueueItem:
        """Update queue item draft, tone (`professional`/`friendly`/`local`), or approval state."""
        if tone is not None and tone not in TONES:
            raise ValueError(f"不支持的语气档位: {tone!r}")
        if status is not None and status not in ("pending", "approved"):
            raise ValueError("通过更新接口仅支持将状态改为 pending 或 approved；发送请走回复接口")

        with self._lock:
            items = self._load_all(profile_id)
            for idx, existing in enumerate(items):
                if existing.id != item_id:
                    continue
                new_tone = tone or existing.tone
                if draft is not None:
                    new_draft = draft.strip()
                elif tone is not None and tone != existing.tone and profile is not None:
                    new_draft = generate_draft(
                        {
                            "author": existing.author,
                            "comment": existing.comment,
                            "post_title": existing.post_title,
                            "platform": existing.platform,
                        },
                        profile,
                        tone,
                    )
                else:
                    new_draft = existing.draft
                if not new_draft:
                    raise ValueError("草稿内容不能为空")
                updated = existing.model_copy(update={
                    "tone": new_tone,
                    "draft": new_draft,
                    "status": status or existing.status,
                    "updated_at": utc_now_iso(),
                })
                items[idx] = updated
                self._save_all(profile_id, items)
                return updated
        raise KeyError(f"队列项不存在: {item_id}")

    def save_item(self, profile_id: str, item: QueueItem) -> QueueItem:
        """Persist an updated QueueItem (e.g. after reply dispatch)."""
        with self._lock:
            items = self._load_all(profile_id)
            for idx, existing in enumerate(items):
                if existing.id == item.id:
                    items[idx] = item
                    self._save_all(profile_id, items)
                    return item
            items.insert(0, item)
            self._save_all(profile_id, items)
            return item

    def delete_item(self, profile_id: str, item_id: str) -> bool:
        with self._lock:
            items = self._load_all(profile_id)
            remaining = [it for it in items if it.id != item_id]
            if len(remaining) == len(items):
                return False
            self._save_all(profile_id, remaining)
            return True
