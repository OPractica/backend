"""add series_id and recurrence to meeting_room_bookings

Revision ID: b7d2e9f4a1c3
Revises: a1b2c3d4e5f6
Create Date: 2026-12-05 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2e9f4a1c3"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "meeting_room_bookings", sa.Column("series_id", sa.Uuid(), nullable=True)
    )
    op.create_index(
        "ix_meeting_room_bookings_series_id", "meeting_room_bookings", ["series_id"]
    )
    # Existing bookings are single meetings
    op.add_column(
        "meeting_room_bookings",
        sa.Column("recurrence", sa.String(), server_default="none", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("meeting_room_bookings", "recurrence")
    op.drop_index("ix_meeting_room_bookings_series_id", "meeting_room_bookings")
    op.drop_column("meeting_room_bookings", "series_id")
