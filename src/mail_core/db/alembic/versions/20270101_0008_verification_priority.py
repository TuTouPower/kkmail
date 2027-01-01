"""Background verification index priority and metadata-only recheck marker."""
import sqlalchemy as sa
from alembic import op

revision = "20270101_0008"
down_revision = "20270101_0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "messages",
        sa.Column("code_dirty", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION invalidate_message_code() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME = 'messages' THEN
                NEW.has_code := NULL;
                IF OLD.has_code IS NOT NULL THEN
                    NEW.code_dirty := TRUE;
                END IF;
                RETURN NEW;
            END IF;
            UPDATE messages SET has_code = NULL, code_dirty = TRUE
            WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.message_id ELSE NEW.message_id END
              AND has_code IS NOT NULL;
            RETURN NULL;
        END $$
        """
    )
    op.drop_index("ix_messages_codes_pending", table_name="messages")
    op.create_index(
        "ix_messages_codes_pending",
        "messages",
        [sa.text("code_dirty DESC"), sa.text("sort_time DESC NULLS LAST"), sa.text("id DESC")],
        postgresql_where=sa.text("has_code IS NULL"),
    )


def downgrade():
    op.drop_index("ix_messages_codes_pending", table_name="messages")
    op.create_index(
        "ix_messages_codes_pending",
        "messages",
        ["id"],
        postgresql_where=sa.text("has_code IS NULL"),
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION invalidate_message_code() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME = 'messages' THEN
                NEW.has_code := NULL;
                RETURN NEW;
            END IF;
            UPDATE messages SET has_code = NULL
            WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.message_id ELSE NEW.message_id END;
            RETURN NULL;
        END $$
        """
    )
    op.drop_column("messages", "code_dirty")
