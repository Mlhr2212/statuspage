import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

VALID_INTERVALS = (30, 60)
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,62}$")
RESERVED_SLUGS = {
    "api",
    "admin",
    "status",
    "s",
    "app",
    "www",
    "dashboard",
    "login",
    "signup",
    "logout",
    "backend",
    "public",
    "static",
    "new",
    "settings",
    "incidents",
    "monitors",
    "health",
    "healthz",
    "readyz",
}


# ---------- auth ----------


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    name: str = Field(default="", max_length=120)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    name: str
    created_at: datetime


# ---------- monitors ----------


class MonitorIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=2048)
    expected_status: int = Field(default=200, ge=100, le=599)
    interval_seconds: Literal[30, 60] = 60
    timeout_seconds: int = Field(default=10, ge=1, le=30)

    @field_validator("url")
    @classmethod
    def _url_shape(cls, v: str) -> str:
        v = v.strip()
        if not v.lower().startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return v

    @field_validator("timeout_seconds")
    @classmethod
    def _timeout_below_interval(cls, v: int, info) -> int:
        interval = info.data.get("interval_seconds")
        if interval is not None and v >= interval:
            raise ValueError("timeout_seconds must be less than interval_seconds")
        return v


class MonitorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: str | None = Field(default=None, min_length=8, max_length=2048)
    expected_status: int | None = Field(default=None, ge=100, le=599)
    interval_seconds: Literal[30, 60] | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=30)

    @field_validator("url")
    @classmethod
    def _url_shape(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v.lower().startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return v


class MonitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    url: str
    expected_status: int
    interval_seconds: int
    timeout_seconds: int
    is_paused: bool
    state: str
    next_due_at: datetime
    last_checked_at: datetime | None
    created_at: datetime


class PreviewCheckIn(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    expected_status: int = Field(default=200, ge=100, le=599)
    timeout_seconds: int = Field(default=10, ge=1, le=30)


class PreviewCheckOut(BaseModel):
    success: bool
    http_status: int | None
    latency_ms: int | None
    error_category: str | None
    message: str


# ---------- checks / incidents ----------


class CheckResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    scheduled_at: datetime
    checked_at: datetime
    success: bool
    http_status: int | None
    error_category: str | None
    latency_ms: int | None


class IncidentEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    event_type: str
    message: str
    created_at: datetime


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    monitor_id: UUID
    opened_at: datetime
    resolved_at: datetime | None
    summary: str
    events: list[IncidentEventOut] = []


# ---------- stats ----------


class WindowStat(BaseModel):
    samples: int
    successes: int
    uptime_pct: float | None  # None when there are no samples
    p50_ms: float | None
    p95_ms: float | None


class MonitorStats(BaseModel):
    monitor_id: UUID
    state: str  # confirmed state (up/down/pending/paused)
    stale: bool  # true when checks are overdue — presentation-only "unknown"
    last_checked_at: datetime | None
    windows: dict[str, WindowStat]  # keys: "24h", "7d", "30d"


class LatencyPoint(BaseModel):
    ts: datetime
    latency_ms: float | None
    success_rate: float | None  # None when bucket has no samples


class LatencySeries(BaseModel):
    range: str
    bucket_seconds: int
    points: list[LatencyPoint]


# ---------- status pages ----------


class StatusPageIn(BaseModel):
    slug: str = Field(min_length=3, max_length=64)
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    is_enabled: bool = True
    monitor_ids: list[UUID] = []

    @field_validator("slug")
    @classmethod
    def _slug_valid(cls, v: str) -> str:
        v = v.strip()
        if not SLUG_RE.match(v):
            raise ValueError("Slug must be 3-63 chars of lowercase letters, digits and hyphens")
        if v in RESERVED_SLUGS:
            raise ValueError("That slug is reserved")
        return v


class StatusPageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    slug: str
    title: str
    description: str
    is_enabled: bool
    monitor_ids: list[UUID] = []


class PublicIncidentOut(BaseModel):
    opened_at: datetime
    resolved_at: datetime | None
    summary: str
    duration_seconds: float | None


class PublicMonitorOut(BaseModel):
    id: UUID  # opaque identifier, safe to expose for correlation
    name: str
    state: str  # up | down | pending | paused | unknown(stale)
    uptime: dict[str, float | None]  # "24h"/"7d"/"30d" -> pct or None
    ongoing_incident_since: datetime | None = None


class PublicStatusPageOut(BaseModel):
    slug: str
    title: str
    description: str
    overall_state: str  # operational | degraded | outage | unknown
    monitors: list[PublicMonitorOut]
    incidents: dict[str, list[PublicIncidentOut]]  # keyed by monitor id


# ---------- notifications (V2) ----------


class NotificationChannelIn(BaseModel):
    type: Literal["email", "slack"]
    target: str = Field(min_length=3, max_length=512)


class NotificationChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    type: str
    target: str
    verified: bool
    created_at: datetime
