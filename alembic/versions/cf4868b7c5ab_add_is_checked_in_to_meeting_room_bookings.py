"""add is_checked_in to meeting_room_bookings

Revision ID: cf4868b7c5ab
Revises: 723df0b503fb
Create Date: 2026-11-30 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "cf4868b7c5ab"
down_revision: str | Sequence[str] | None = "723df0b503fb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing room bookings were never checked in, so the default is false
    op.add_column(
        "meeting_room_bookings",
        sa.Column(
            "is_checked_in",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("meeting_room_bookings", "is_checked_in")
