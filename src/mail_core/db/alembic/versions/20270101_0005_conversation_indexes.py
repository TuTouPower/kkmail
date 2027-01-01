"""Look up immediate reply edges without loading an account's complete graph."""
import sqlalchemy as sa
from alembic import op

revision = "20270101_0005"
down_revision = "20261230_0004"
branch_labels = None
depends_on = None


def upgrade():
    for position in (0, 1):
        op.create_index(f"ix_message_bodies_link_{position}", "message_bodies",
                        [sa.text(f"(reply_link ->> {position})")], postgresql_using="hash")
    op.create_index("ix_message_bodies_pending", "message_bodies", ["message_id"],
                    postgresql_where=sa.text("reply_link IS NULL"))


def downgrade():
    op.drop_index("ix_message_bodies_pending", table_name="message_bodies")
    for position in (0, 1):
        op.drop_index(f"ix_message_bodies_link_{position}", table_name="message_bodies")
