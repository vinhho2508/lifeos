"""user settings: reasoning level of the chat model

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007"
down_revision: Union[str, Sequence[str], None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "user_settings",
        sa.Column("reasoning_level", sa.String(length=10), server_default="low", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("user_settings", "reasoning_level")
