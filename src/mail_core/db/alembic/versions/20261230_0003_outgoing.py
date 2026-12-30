"""Local drafts and one-shot submissions."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "20261230_0003"
down_revision = "20261212_0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "outgoing_messages",
        sa.Column("id", UUID(), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("content", JSONB(), nullable=False),
        sa.Column("refused", JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "outgoing_files",
        sa.Column("id", UUID(), primary_key=True),
        sa.Column("draft_id", UUID(), sa.ForeignKey("outgoing_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plain_size", sa.Integer(), nullable=False),
        sa.Column("blob_id", UUID(), sa.ForeignKey("message_blobs.id"), nullable=False),
    )
    for key in ("draft_id", "blob_id"):
        op.create_index("ix_outgoing_files_" + key, "outgoing_files", [key])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM outgoing_messages)")):
        raise RuntimeError("Back up and preserve outgoing messages before downgrade")
    op.drop_table("outgoing_files")
    op.drop_table("outgoing_messages")
