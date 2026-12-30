"""Add the kept copies: video files the Trash refused, kept visible in a channel folder.

When the Trash refuses the old file of a re-download, or a finished video file
that a cleanup finds in a temp folder, the file is moved into the channel
folder under a visible, free name ("<title> (kept copy).mkv"), never deleted
(R-QA-09, D-097). The app no longer treats it as the video. It remembers the
file here, to name it in a notice until the user dismisses it, and to list it
when the files of the channel go to the Trash. Removing the channel removes
what it remembers.

Tests: backend/tests/migrations/test_0012_old_copies.py
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade() -> None:
    """Create ``old_copies``."""
    op.create_table(
        "old_copies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "channel_id",
            sa.Text(),
            sa.ForeignKey("channels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("video_id", sa.Text(), nullable=True),
        sa.Column("dismissed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.Integer(), nullable=False),
    )
