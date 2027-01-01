"""Index local code presence only. NULL means not yet inspected."""
import sqlalchemy as sa
from alembic import op

revision = "20270101_0006"
down_revision = "20270101_0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("messages", sa.Column("has_code", sa.Boolean()))
    op.create_index("ix_messages_codes_pending", "messages", ["id"], postgresql_where=sa.text("has_code IS NULL"))
    op.create_index("ix_messages_codes_time", "messages", [sa.text("sort_time DESC NULLS LAST"), sa.text("id DESC")],
                    postgresql_where=sa.text("has_code IS TRUE"))
    op.execute("""
        CREATE FUNCTION invalidate_message_code() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME = 'messages' THEN
                NEW.has_code := NULL;
                RETURN NEW;
            END IF;
            UPDATE messages SET has_code = NULL
            WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.message_id ELSE NEW.message_id END;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER code_metadata_changed BEFORE UPDATE OF subject, snippet ON messages
        FOR EACH ROW WHEN (OLD.subject IS DISTINCT FROM NEW.subject OR OLD.snippet IS DISTINCT FROM NEW.snippet)
        EXECUTE FUNCTION invalidate_message_code()
    """)
    op.execute("""
        CREATE TRIGGER code_body_changed AFTER INSERT OR DELETE OR UPDATE OF text_plain, text_html ON message_bodies
        FOR EACH ROW EXECUTE FUNCTION invalidate_message_code()
    """)


def downgrade():
    op.execute("DROP TRIGGER code_body_changed ON message_bodies")
    op.execute("DROP TRIGGER code_metadata_changed ON messages")
    op.execute("DROP FUNCTION invalidate_message_code()")
    op.drop_index("ix_messages_codes_time", table_name="messages")
    op.drop_index("ix_messages_codes_pending", table_name="messages")
    op.drop_column("messages", "has_code")
