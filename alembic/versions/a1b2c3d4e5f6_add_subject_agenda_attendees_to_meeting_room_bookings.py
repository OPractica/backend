"""add subject, agenda and attendees to meeting_room_bookings

Revision ID: a1b2c3d4e5f6
Revises: cf4868b7c5ab
Create Date: 2026-12-04 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "cf4868b7c5ab"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing bookings have no subject, so the default is an empty string
    op.add_column(
        "meeting_room_bookings",
        sa.Column("subject", sa.String(), server_default="", nullable=False),
    )
    op.add_column(
        "meeting_room_bookings", sa.Column("agenda", sa.Text(), nullable=True)
    )
    op.create_table(
        "meeting_room_booking_attendees",
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["booking_id"], ["meeting_room_bookings.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("booking_id", "user_id"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("meeting_room_booking_attendees")
    op.drop_column("meeting_room_bookings", "agenda")
    op.drop_column("meeting_room_bookings", "subject")
