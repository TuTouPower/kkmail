"""Order visible local outbox records without indexing accepted receipts."""
from alembic import op
import sqlalchemy as sa

revision = "20270101_0007"
down_revision = "20270101_0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_outgoing_visible_page", "outgoing_messages", ["updated_at", "id"],
                    postgresql_where=sa.text("state <> 'accepted'"))


def downgrade():
    op.drop_index("ix_outgoing_visible_page", table_name="outgoing_messages")
