"""Cache derived reply edges alongside parsed message bodies."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261230_0004"
down_revision = "20261230_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("message_bodies", sa.Column("reply_link", JSONB()))


def downgrade():
    op.drop_column("message_bodies", "reply_link")
