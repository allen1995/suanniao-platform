"""Unified snapshot schemas for accounts and works across CLI and Playwright."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = 1

DataSource = Literal["cli", "playwright", "merged"]
FieldSource = Literal["cli", "playwright", "merged"]

ACCOUNT_PROVENANCE_FIELDS: tuple[str, ...] = (
    "nickname",
    "followers",
    "following",
    "total_likes",
    "works_count",
)

WORK_PROVENANCE_FIELDS: tuple[str, ...] = (
    "work_id",
    "group_id",
    "open_user_id",
    "account_id",
    "title",
    "desc",
    "caption",
    "create_time_ms",
    "cover_url",
    "share_url",
    "play_count",
    "digg_count",
    "comment_count",
    "share_count",
    "collect_count",
    "is_user_digged",
    "is_collected",
)

CLI_AUTHORITATIVE_WORK_FIELDS: tuple[str, ...] = (
    "work_id",
    "group_id",
    "open_user_id",
    "account_id",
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
)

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


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601."""
    return datetime.now(timezone.utc).isoformat()


def parse_iso_datetime(value: str | datetime) -> datetime:
    """Parse a timezone-aware ISO-8601 timestamp or datetime object."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("fetched_at must not be empty")
        normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
        parsed = datetime.fromisoformat(normalized)
    else:
        raise ValueError("fetched_at must be an ISO-8601 string or datetime")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("fetched_at must include timezone info")
    if not 1970 <= parsed.year <= 9999:
        raise ValueError("fetched_at year out of range")
    return parsed


def normalize_date_str(value: str | date) -> str:
    """Validate and normalize a snapshot calendar date to YYYY-MM-DD."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        text = value.strip()
        if len(text) != 10:
            raise ValueError("date must be formatted as YYYY-MM-DD")
        return date.fromisoformat(text).isoformat()
    raise ValueError("date must be a YYYY-MM-DD string or datetime.date")


def _reject_bool_int(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("boolean values are not valid integers")
    return value


def _normalize_platform(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("platform must be a non-empty string")
    return value.strip().lower()


def _require_non_empty_str(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value.strip()


def _is_field_populated(field_name: str, value: Any) -> bool:
    if value is None:
        return False
    if field_name in _WORK_STRING_FIELDS or field_name == "nickname":
        return isinstance(value, str) and value.strip() != ""
    return True


NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_int)]


class AccountSnapshot(BaseModel):
    """Daily account-level metrics snapshot stored at accounts/<platform>/<account_id>/YYYY-MM-DD.json."""

    model_config = ConfigDict(extra="ignore")

    version: int = Field(default=SCHEMA_VERSION, ge=1)
    platform: str
    account_id: str
    date: str = ""
    nickname: str | None = None
    followers: NonBoolInt | None = Field(default=None, ge=0)
    following: NonBoolInt | None = Field(default=None, ge=0)
    total_likes: NonBoolInt | None = Field(default=None, ge=0)
    works_count: NonBoolInt | None = Field(default=None, ge=0)
    followers_delta_7d: NonBoolInt | None = None
    following_delta_7d: NonBoolInt | None = None
    total_likes_delta_7d: NonBoolInt | None = None
    works_count_delta_7d: NonBoolInt | None = None
    delta_7d_baseline_date: str | None = None
    src: DataSource
    field_sources: dict[str, FieldSource] = Field(default_factory=dict)
    fetched_at: str = Field(default_factory=utc_now_iso)

    @field_validator("platform")
    @classmethod
    def _validate_platform(cls, value: str) -> str:
        return _normalize_platform(value)

    @field_validator("account_id")
    @classmethod
    def _validate_account_id(cls, value: str) -> str:
        return _require_non_empty_str(value, "account_id")

    @field_validator("fetched_at", mode="before")
    @classmethod
    def _validate_fetched_at(cls, value: str | datetime) -> str:
        return parse_iso_datetime(value).isoformat()

    @field_validator("delta_7d_baseline_date", mode="before")
    @classmethod
    def _validate_baseline_date(cls, value: str | date | None) -> str | None:
        if value is None or value == "":
            return None
        return normalize_date_str(value)

    @model_validator(mode="after")
    def _finalize(self) -> AccountSnapshot:
        if not self.date:
            self.date = parse_iso_datetime(self.fetched_at).astimezone(timezone.utc).date().isoformat()
        else:
            self.date = normalize_date_str(self.date)

        if self.src in ("cli", "playwright"):
            for field_name in ACCOUNT_PROVENANCE_FIELDS:
                if field_name not in self.field_sources and _is_field_populated(
                    field_name, getattr(self, field_name)
                ):
                    self.field_sources[field_name] = self.src
        return self

    @property
    def deltas_7d(self) -> dict[str, int | None] | None:
        """Return 7-day deltas dictionary when available, or None when history is insufficient."""
        if self.delta_7d_baseline_date is None and all(
            getattr(self, attr) is None
            for attr in (
                "followers_delta_7d",
                "following_delta_7d",
                "total_likes_delta_7d",
                "works_count_delta_7d",
            )
        ):
            return None
        return {
            "followers": self.followers_delta_7d,
            "following": self.following_delta_7d,
            "total_likes": self.total_likes_delta_7d,
            "works_count": self.works_count_delta_7d,
        }


class WorkSnapshot(BaseModel):
    """Unified work-level metrics and metadata snapshot across CLI and Playwright sources."""

    model_config = ConfigDict(extra="ignore")

    version: int = Field(default=SCHEMA_VERSION, ge=1)
    work_id: str
    platform: str
    group_id: str | None = None
    open_user_id: str | None = None
    account_id: str | None = None
    title: str = ""
    desc: str = ""
    caption: str | None = None
    create_time_ms: NonBoolInt | None = Field(default=None, ge=0)
    cover_url: str | None = None
    share_url: str | None = None
    play_count: NonBoolInt | None = Field(default=None, ge=0)
    digg_count: NonBoolInt | None = Field(default=None, ge=0)
    comment_count: NonBoolInt | None = Field(default=None, ge=0)
    share_count: NonBoolInt | None = Field(default=None, ge=0)
    collect_count: NonBoolInt | None = Field(default=None, ge=0)
    is_user_digged: bool | None = None
    is_collected: bool | None = None
    src: DataSource
    field_sources: dict[str, FieldSource] = Field(default_factory=dict)
    fetched_at: str = Field(default_factory=utc_now_iso)

    @field_validator("work_id")
    @classmethod
    def _validate_work_id(cls, value: str) -> str:
        return _require_non_empty_str(value, "work_id")

    @field_validator("platform")
    @classmethod
    def _validate_platform(cls, value: str) -> str:
        return _normalize_platform(value)

    @field_validator("fetched_at", mode="before")
    @classmethod
    def _validate_fetched_at(cls, value: str | datetime) -> str:
        return parse_iso_datetime(value).isoformat()

    @model_validator(mode="after")
    def _finalize(self) -> WorkSnapshot:
        if self.src in ("cli", "playwright"):
            for field_name in WORK_PROVENANCE_FIELDS:
                if field_name not in self.field_sources and _is_field_populated(
                    field_name, getattr(self, field_name)
                ):
                    self.field_sources[field_name] = self.src
        return self


class WorksDailySnapshot(BaseModel):
    """Daily collection of WorkSnapshot records stored at works/<platform>/YYYY-MM-DD.json."""

    model_config = ConfigDict(extra="ignore")

    version: int = Field(default=SCHEMA_VERSION, ge=1)
    platform: str
    date: str
    fetched_at: str = Field(default_factory=utc_now_iso)
    sources: list[DataSource] = Field(default_factory=list)
    count: int = Field(default=0, ge=0)
    works: list[WorkSnapshot] = Field(default_factory=list)

    @field_validator("platform")
    @classmethod
    def _validate_platform(cls, value: str) -> str:
        return _normalize_platform(value)

    @field_validator("date", mode="before")
    @classmethod
    def _validate_date(cls, value: str | date) -> str:
        return normalize_date_str(value)

    @field_validator("fetched_at", mode="before")
    @classmethod
    def _validate_fetched_at(cls, value: str | datetime) -> str:
        return parse_iso_datetime(value).isoformat()

    @model_validator(mode="after")
    def _sync_summary(self) -> WorksDailySnapshot:
        for work in self.works:
            if work.platform != self.platform:
                raise ValueError(
                    f"work platform {work.platform!r} does not match snapshot platform {self.platform!r}"
                )
        self.count = len(self.works)
        seen_sources: list[DataSource] = []
        for work in self.works:
            if work.src not in seen_sources:
                seen_sources.append(work.src)
        self.sources = seen_sources
        return self
