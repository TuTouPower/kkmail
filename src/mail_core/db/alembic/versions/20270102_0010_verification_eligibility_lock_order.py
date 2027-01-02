"""Unify verification scan eligibility lock order and recompute from latest account."""
from alembic import op

revision = "20270102_0010"
down_revision = "20270102_0009"
branch_labels = None
depends_on = None


PREDICATE_0010 = """
        CREATE OR REPLACE FUNCTION verification_scan_eligible(target_message uuid, target_account uuid)
        RETURNS boolean
        LANGUAGE sql STABLE AS $$
            SELECT
                EXISTS (
                    SELECT 1
                    FROM accounts a
                    WHERE a.id = target_account
                      AND a.sync_enabled IS TRUE
                )
                AND EXISTS (
                    SELECT 1
                    FROM message_locations ml
                    JOIN folders f ON f.id = ml.folder_id
                    WHERE ml.message_id = target_message
                      AND f.account_id = target_account
                      AND f.role IN ('inbox', 'archive', 'other', 'junk')
                      AND f.remote_state = 'active'
                )
        $$
"""

REFRESH_0010 = """
        CREATE OR REPLACE FUNCTION refresh_message_scan_eligible(target_id uuid) RETURNS void
        LANGUAGE plpgsql AS $$
        DECLARE
            target_account uuid;
            eligible boolean;
        BEGIN
            SELECT account_id INTO target_account
            FROM messages
            WHERE id = target_id
            FOR UPDATE;
            IF NOT FOUND THEN
                RETURN;
            END IF;

            SELECT verification_scan_eligible(target_id, target_account) INTO eligible;
            UPDATE messages
            SET scan_eligible = eligible
            WHERE id = target_id
              AND scan_eligible IS DISTINCT FROM eligible;
        END $$
"""

ACCOUNT_AFTER_0010 = """
        CREATE OR REPLACE FUNCTION account_scan_eligible_trigger() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM 1
            FROM messages m
            WHERE m.account_id = NEW.id
            ORDER BY m.id
            FOR UPDATE;

            WITH computed AS (
                SELECT m.id, verification_scan_eligible(m.id, NEW.id) AS eligible
                FROM messages m
                WHERE m.account_id = NEW.id
            )
            UPDATE messages m
            SET scan_eligible = computed.eligible
            FROM computed
            WHERE m.id = computed.id
              AND m.scan_eligible IS DISTINCT FROM computed.eligible;
            RETURN NULL;
        END $$
"""

FOLDER_AFTER_0010 = """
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

            PERFORM 1
            FROM messages m
            WHERE EXISTS (
                SELECT 1
                FROM message_locations ml
                WHERE ml.message_id = m.id
                  AND ml.folder_id = NEW.id
            )
            ORDER BY m.id
            FOR UPDATE;

            WITH computed AS (
                SELECT m.id, verification_scan_eligible(m.id, m.account_id) AS eligible
                FROM messages m
                WHERE EXISTS (
                    SELECT 1
                    FROM message_locations ml
                    WHERE ml.message_id = m.id
                      AND ml.folder_id = NEW.id
                )
            )
            UPDATE messages m
            SET scan_eligible = computed.eligible
            FROM computed
            WHERE m.id = computed.id
              AND m.scan_eligible IS DISTINCT FROM computed.eligible;
            RETURN NULL;
        END $$
"""

MESSAGE_ACCOUNT_0010 = """
        CREATE OR REPLACE FUNCTION message_account_scan_eligible_trigger() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM 1
            FROM messages
            WHERE id = NEW.id
            FOR UPDATE;

            PERFORM 1
            FROM accounts a
            WHERE a.id = NEW.account_id
            FOR SHARE;

            NEW.scan_eligible := verification_scan_eligible(NEW.id, NEW.account_id);
            RETURN NEW;
        END $$
"""

LOCATION_LOCK_0010 = """
        CREATE OR REPLACE FUNCTION message_location_scan_eligible_lock_trigger() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM 1
                FROM folders f
                WHERE f.id IN (
                    SELECT ml.folder_id
                    FROM message_locations ml
                    WHERE ml.message_id = OLD.message_id
                    UNION
                    SELECT OLD.folder_id
                )
                ORDER BY f.id
                FOR SHARE;
                PERFORM 1
                FROM accounts a
                WHERE a.id IN (
                    SELECT m.account_id
                    FROM messages m
                    WHERE m.id = OLD.message_id
                )
                ORDER BY a.id
                FOR SHARE;
                PERFORM 1
                FROM messages m
                WHERE m.id = OLD.message_id
                FOR UPDATE;
                RETURN OLD;
            ELSIF TG_OP = 'UPDATE' THEN
                PERFORM 1
                FROM folders f
                WHERE f.id IN (
                    SELECT ml.folder_id
                    FROM message_locations ml
                    WHERE ml.message_id IN (OLD.message_id, NEW.message_id)
                    UNION
                    SELECT OLD.folder_id
                    UNION
                    SELECT NEW.folder_id
                )
                ORDER BY f.id
                FOR SHARE;
                PERFORM 1
                FROM accounts a
                WHERE a.id IN (
                    SELECT m.account_id
                    FROM messages m
                    WHERE m.id IN (OLD.message_id, NEW.message_id)
                )
                ORDER BY a.id
                FOR SHARE;
                PERFORM 1
                FROM messages m
                WHERE m.id IN (OLD.message_id, NEW.message_id)
                ORDER BY m.id
                FOR UPDATE;
                RETURN NEW;
            END IF;
            PERFORM 1
            FROM folders f
            WHERE f.id IN (
                SELECT ml.folder_id
                FROM message_locations ml
                WHERE ml.message_id = NEW.message_id
                UNION
                SELECT NEW.folder_id
            )
            ORDER BY f.id
            FOR SHARE;
            PERFORM 1
            FROM accounts a
            WHERE a.id IN (
                SELECT m.account_id
                FROM messages m
                WHERE m.id = NEW.message_id
            )
            ORDER BY a.id
            FOR SHARE;
            PERFORM 1
            FROM messages m
            WHERE m.id = NEW.message_id
            FOR UPDATE;
            RETURN NEW;
        END $$
"""

REFRESH_0009 = """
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
"""

ACCOUNT_AFTER_0009 = """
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
"""

FOLDER_AFTER_0009 = """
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
"""

MESSAGE_ACCOUNT_0009 = """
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
"""


def upgrade():
    op.execute(PREDICATE_0010)
    op.execute(REFRESH_0010)
    op.execute(ACCOUNT_AFTER_0010)
    op.execute(FOLDER_AFTER_0010)
    op.execute(MESSAGE_ACCOUNT_0010)
    op.execute(LOCATION_LOCK_0010)
    op.execute("""
        CREATE TRIGGER message_location_scan_eligible_lock
        BEFORE INSERT OR UPDATE OR DELETE ON message_locations
        FOR EACH ROW
        EXECUTE FUNCTION message_location_scan_eligible_lock_trigger()
    """)
    # Repair any stale eligibility left by the previous lock order.
    op.execute("""
        WITH computed AS (
            SELECT m.id, verification_scan_eligible(m.id, m.account_id) AS eligible
            FROM messages m
        )
        UPDATE messages m
        SET scan_eligible = computed.eligible
        FROM computed
        WHERE m.id = computed.id
          AND m.scan_eligible IS DISTINCT FROM computed.eligible
    """)


def downgrade():
    op.execute("DROP TRIGGER message_location_scan_eligible_lock ON message_locations")
    op.execute("DROP FUNCTION message_location_scan_eligible_lock_trigger()")
    op.execute(MESSAGE_ACCOUNT_0009)
    op.execute(FOLDER_AFTER_0009)
    op.execute(ACCOUNT_AFTER_0009)
    op.execute(REFRESH_0009)
    op.execute("DROP FUNCTION verification_scan_eligible(uuid, uuid)")
