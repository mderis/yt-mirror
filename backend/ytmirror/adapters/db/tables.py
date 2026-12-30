"""The SQLAlchemy table classes (docs/ARCHITECTURE.md section 5).

All timestamps are integers: seconds since the Unix epoch, UTC. Every table
has ``created_at`` and ``updated_at``. A change to a table needs a migration
in ``backend/ytmirror/migrations/versions/`` in the same commit.

Tests: backend/tests/migrations/test_schema_matches_tables.py
"""

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, LargeBinary, Text, false, true
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class of all table classes."""


class SettingRow(Base):
    """One general setting: a key and its value as JSON text."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class AppMetaRow(Base):
    """One fact the app keeps about itself, for example when its setup completed."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class ChannelRow(Base):
    """One channel the user added."""

    __tablename__ = "channels"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    handle: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    folder: Mapped[str] = mapped_column(Text, nullable=False)
    folder_is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False)
    quality: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_mirror: Mapped[bool] = mapped_column(Boolean, nullable=False)
    mirror_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False)
    first_listed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_check_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_full_check_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_check_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_check_error_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    folder_created: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    check_retries: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    missing_left: Mapped[int | None] = mapped_column(Integer, nullable=True)
    auto_mirror_asked: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class VideoRow(Base):
    """One regular video of a channel."""

    __tablename__ = "videos"
    __table_args__ = (
        Index("ix_videos_channel_position", "channel_id", "channel_position"),
        Index("ix_videos_channel_status", "channel_id", "status"),
        Index("ix_videos_status", "status"),
        Index("ix_videos_exact", "published_exact", "gone"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    channel_id: Mapped[str] = mapped_column(
        Text, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    view_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_exact: Mapped[bool] = mapped_column(Boolean, nullable=False)
    published_precision: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    channel_position: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    excluded: Mapped[bool] = mapped_column(Boolean, nullable=False)
    excluded_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    exclude_exception: Mapped[bool] = mapped_column(Boolean, nullable=False)
    missing_checks: Mapped[int] = mapped_column(Integer, nullable=False)
    gone: Mapped[bool] = mapped_column(Boolean, nullable=False)
    first_seen_at: Mapped[int] = mapped_column(Integer, nullable=False)
    last_seen_at: Mapped[int] = mapped_column(Integer, nullable=False)
    seen_in_first_listing: Mapped[bool] = mapped_column(Boolean, nullable=False)
    file_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vcodec: Mapped[str | None] = mapped_column(Text, nullable=True)
    acodec: Mapped[str | None] = mapped_column(Text, nullable=True)
    has_subtitles: Mapped[str | None] = mapped_column(Text, nullable=True)
    downloaded_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    placing_file: Mapped[str | None] = mapped_column(Text, nullable=True)
    rename_from: Mapped[str | None] = mapped_column(Text, nullable=True)
    rename_to: Mapped[str | None] = mapped_column(Text, nullable=True)
    replacing: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class JobRow(Base):
    """One queued, running or finished piece of work on a video (R-LG-02)."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_state_priority", "state", "priority"),
        Index("ix_jobs_video", "video_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    video_id: Mapped[str] = mapped_column(
        Text, ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    quality: Mapped[str] = mapped_column(Text, nullable=False)
    progress: Mapped[float | None] = mapped_column(Float, nullable=True)
    stage: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finished_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    by_hand: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    not_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    formats: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class VideoEventRow(Base):
    """One status change of a video, never changed once written (R-LG-03)."""

    __tablename__ = "video_events"
    __table_args__ = (Index("ix_video_events_video_at", "video_id", "at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(
        Text, ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
    )
    at: Mapped[int] = mapped_column(Integer, nullable=False)
    from_status: Mapped[str] = mapped_column(Text, nullable=False)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    job_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class PendingSideFileRow(Base):
    """A side file of a synced video that is still to be written (R-MD-02, R-MD-05)."""

    __tablename__ = "pending_side_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(
        Text, ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
    )
    path: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class OldCopyRow(Base):
    """A video file the Trash refused, kept visible in a channel folder (R-QA-09, D-097)."""

    __tablename__ = "old_copies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[str] = mapped_column(
        Text, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    video_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    dismissed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)


class DateFetchRow(Base):
    """What the exact-date fetch keeps for one video without an exact date (R-DT-06, R-DT-13)."""

    __tablename__ = "date_fetch_queue"

    video_id: Mapped[str] = mapped_column(
        Text, ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_try_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_left_out_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)
