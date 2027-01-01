"""user session key

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2027-01-01 00:00:00.000000

Existing users keep NULL, which matches the access tokens they already hold (those carry no key), so nobody is
signed out by the upgrade. The first password change or "sign out everywhere" sets a random key, and from then on
tokens without it are refused.

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f4a5b6c7d8e9"
down_revision: Union[str, Sequence[str], None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("session_key", sa.String(length=64), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("session_key")
