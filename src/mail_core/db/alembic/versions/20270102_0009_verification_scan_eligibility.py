"""Maintain row-local verification scan eligibility and index only eligible pending rows."""
import sqlalchemy as sa
from alembic import op

revision = "20270102_0009"
down_revision = "20270101_0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "messages",
        sa.Column(
            "scan_eligible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION refresh_message_scan_eligible(target_id uuid) RETURNS void
        LANGUAGE plpgsql AS $$
        DECLARE
            target_account uuid;
            eligible boolean;
        BEGIN
            SELECT account_id INTO target_account FROM messages WHERE id = target_id;
            IF NOT FOUND THEN
                RETURN;
            END IF;

            PERFORM 1
            FROM folders f
            WHERE f.id IN (
                SELECT ml.folder_id FROM message_locations ml WHERE ml.message_id = target_id
            )
            ORDER BY f.id
            FOR SHARE;

            PERFORM 1 FROM accounts a WHERE a.id = target_account FOR SHARE;

            SELECT account_id INTO target_account FROM messages WHERE id = target_id FOR UPDATE;
            IF NOT FOUND THEN
                RETURN;
            END IF;

            SELECT (
                a.sync_enabled IS TRUE
                AND EXISTS (
                    SELECT 1
                    FROM message_locations ml
                    JOIN folders f ON f.id = ml.folder_id
                    WHERE ml.message_id = m.id
                      AND f.account_id = m.account_id
                      AND f.role IN ('inbox', 'archive', 'other', 'junk')
                      AND f.remote_state = 'active'
                )
            )
            INTO eligible
            FROM messages m
            JOIN accounts a ON a.id = m.account_id
            WHERE m.id = target_id;

            IF NOT FOUND THEN
                RETURN;
            END IF;

            UPDATE messages
            SET scan_eligible = eligible
            WHERE id = target_id
              AND scan_eligible IS DISTINCT FROM eligible;
        END $$
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION message_location_scan_eligible_trigger() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM refresh_message_scan_eligible(OLD.message_id);
                RETURN NULL;
            ELSIF TG_OP = 'UPDATE' THEN
                PERFORM refresh_message_scan_eligible(OLD.message_id);
                IF NEW.message_id IS DISTINCT FROM OLD.message_id THEN
                    PERFORM refresh_message_scan_eligible(NEW.message_id);
                END IF;
                RETURN NULL;
            END IF;
            PERFORM refresh_message_scan_eligible(NEW.message_id);
            RETURN NULL;
        END $$
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION account_scan_eligible_trigger() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.sync_enabled IS TRUE THEN
                UPDATE messages m
                SET scan_eligible = TRUE
                WHERE m.account_id = NEW.id
                  AND m.scan_eligible IS FALSE
                  AND EXISTS (
                      SELECT 1
                      FROM message_locations ml
                      JOIN folders f ON f.id = ml.folder_id
                      WHERE ml.message_id = m.id
                        AND f.account_id = m.account_id
                        AND f.role IN ('inbox', 'archive', 'other', 'junk')
                        AND f.remote_state = 'active'
                  );
            ELSE
                UPDATE messages
                SET scan_eligible = FALSE
                WHERE account_id = NEW.id
                  AND scan_eligible IS TRUE;
            END IF;
            RETURN NULL;
        END $$
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION folder_scan_eligible_trigger() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM 1
            FROM accounts a
            WHERE a.id = NEW.account_id
               OR a.id IN (
                   SELECT m.account_id
                   FROM messages m
                   JOIN message_locations ml ON ml.message_id = m.id
                   WHERE ml.folder_id = NEW.id
               )
            ORDER BY a.id
            FOR SHARE;

            UPDATE messages m
            SET scan_eligible = (
                a.sync_enabled IS TRUE
                AND EXISTS (
                    SELECT 1
                    FROM message_locations ml
                    JOIN folders f ON f.id = ml.folder_id
                    WHERE ml.message_id = m.id
                      AND f.account_id = m.account_id
                      AND f.role IN ('inbox', 'archive', 'other', 'junk')
                      AND f.remote_state = 'active'
                )
            )
            FROM accounts a
            WHERE a.id = m.account_id
              AND EXISTS (
                  SELECT 1
                  FROM message_locations ml
                  WHERE ml.message_id = m.id
                    AND ml.folder_id = NEW.id
              );
            RETURN NULL;
        END $$
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION message_account_scan_eligible_trigger() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM 1
            FROM folders f
            WHERE f.id IN (
                SELECT ml.folder_id FROM message_locations ml WHERE ml.message_id = NEW.id
            )
            ORDER BY f.id
            FOR SHARE;

            PERFORM 1
            FROM accounts a
            WHERE a.id IN (OLD.account_id, NEW.account_id)
            ORDER BY a.id
            FOR SHARE;

            NEW.scan_eligible := (
                EXISTS (
                    SELECT 1
                    FROM accounts a
                    WHERE a.id = NEW.account_id
                      AND a.sync_enabled IS TRUE
                )
                AND EXISTS (
                    SELECT 1
                    FROM message_locations ml
                    JOIN folders f ON f.id = ml.folder_id
                    WHERE ml.message_id = NEW.id
                      AND f.account_id = NEW.account_id
                      AND f.role IN ('inbox', 'archive', 'other', 'junk')
                      AND f.remote_state = 'active'
                )
            );
            RETURN NEW;
        END $$
    """)

    op.execute("""
        UPDATE messages m
        SET scan_eligible = TRUE
        FROM accounts a
        WHERE a.id = m.account_id
          AND a.sync_enabled IS TRUE
          AND EXISTS (
              SELECT 1
              FROM message_locations ml
              JOIN folders f ON f.id = ml.folder_id
              WHERE ml.message_id = m.id
                AND f.account_id = m.account_id
                AND f.role IN ('inbox', 'archive', 'other', 'junk')
                AND f.remote_state = 'active'
          )
    """)

    op.drop_index("ix_messages_codes_pending", table_name="messages")
    op.create_index(
        "ix_messages_codes_pending",
        "messages",
        [
            sa.text("code_dirty DESC"),
            sa.text("sort_time DESC NULLS LAST"),
            sa.text("id DESC"),
        ],
        postgresql_where=sa.text("has_code IS NULL AND scan_eligible IS TRUE"),
    )
    op.execute("""
        CREATE TRIGGER account_scan_eligible_changed
        AFTER UPDATE OF sync_enabled ON accounts
        FOR EACH ROW
        WHEN (OLD.sync_enabled IS DISTINCT FROM NEW.sync_enabled)
        EXECUTE FUNCTION account_scan_eligible_trigger()
    """)
    op.execute("""
        CREATE TRIGGER folder_scan_eligible_changed
        AFTER UPDATE OF role, remote_state, account_id ON folders
        FOR EACH ROW
        WHEN (
            OLD.role IS DISTINCT FROM NEW.role
            OR OLD.remote_state IS DISTINCT FROM NEW.remote_state
            OR OLD.account_id IS DISTINCT FROM NEW.account_id
        )
        EXECUTE FUNCTION folder_scan_eligible_trigger()
    """)
    op.execute("""
        CREATE TRIGGER message_location_scan_eligible_changed
        AFTER INSERT OR UPDATE OR DELETE ON message_locations
        FOR EACH ROW
        EXECUTE FUNCTION message_location_scan_eligible_trigger()
    """)
    op.execute("""
        CREATE TRIGGER message_account_scan_eligible_changed
        BEFORE UPDATE OF account_id ON messages
        FOR EACH ROW
        WHEN (OLD.account_id IS DISTINCT FROM NEW.account_id)
        EXECUTE FUNCTION message_account_scan_eligible_trigger()
    """)


def downgrade():
    op.execute("DROP TRIGGER message_account_scan_eligible_changed ON messages")
    op.execute("DROP TRIGGER message_location_scan_eligible_changed ON message_locations")
    op.execute("DROP TRIGGER folder_scan_eligible_changed ON folders")
    op.execute("DROP TRIGGER account_scan_eligible_changed ON accounts")
    op.execute("DROP FUNCTION message_account_scan_eligible_trigger()")
    op.execute("DROP FUNCTION folder_scan_eligible_trigger()")
    op.execute("DROP FUNCTION account_scan_eligible_trigger()")
    op.execute("DROP FUNCTION message_location_scan_eligible_trigger()")
    op.execute("DROP FUNCTION refresh_message_scan_eligible(uuid)")
    op.drop_index("ix_messages_codes_pending", table_name="messages")
    op.create_index(
        "ix_messages_codes_pending",
        "messages",
        [
            sa.text("code_dirty DESC"),
            sa.text("sort_time DESC NULLS LAST"),
            sa.text("id DESC"),
        ],
        postgresql_where=sa.text("has_code IS NULL"),
    )
    op.drop_column("messages", "scan_eligible")
