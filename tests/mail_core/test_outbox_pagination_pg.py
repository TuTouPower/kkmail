"""PostgreSQL cost and output contracts for the visible local outbox."""
import os

import pytest
from sqlalchemy import event, text

from mail_core.api.outgoing import messages
from mail_core.db.session import get_engine

pytestmark = pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")


def nodes(plan):
    yield plan
    for child in plan.get("Plans", []):
        yield from nodes(child)


def explained_page(engine, cursor):
    captured = []

    def capture(conn, db_cursor, statement, params, context, many):
        if "outgoing_messages" in statement:
            captured.append((statement, params))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        rows = messages(visible_only=True, limit=50, **cursor)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(captured) == 1
    statement, params = captured[0]
    with engine.connect() as conn:
        plan = conn.exec_driver_sql(
            "EXPLAIN (ANALYZE, BUFFERS, VERBOSE, FORMAT JSON) " + statement, params
        ).scalar()[0]["Plan"]
    return rows, plan


def test_sparse_outbox_page_work_is_bounded():
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO outgoing_messages(id, revision, state, content, refused, updated_at)
            SELECT md5(i::text)::uuid, i,
                CASE WHEN i > 600 THEN 'accepted'
                     WHEN i % 2 = 0 THEN 'partial' ELSE 'draft' END,
                jsonb_build_object('subject', i::text, 'text', 'body', 'files', jsonb_build_array(i)),
                CASE WHEN i % 2 = 0 THEN '["refused@example.org"]'::jsonb ELSE '[]'::jsonb END,
                '2026-01-01'::timestamptz + (i / 4) * interval '1 second'
            FROM generate_series(1, 20600) i
        """))
        conn.exec_driver_sql("ANALYZE outgoing_messages")
        reference = conn.exec_driver_sql("""
            SELECT id, updated_at, revision, state, content->>'subject', refused
            FROM outgoing_messages WHERE state != 'accepted' ORDER BY updated_at DESC, id DESC
        """).all()
    assert len(reference) == 600
    cursor = {}
    for start in range(0, len(reference), 50):
        rows, plan = explained_page(engine, cursor)
        assert [(r.id, r.updated_at, r.revision, r.state, r.subject, r.refused) for r in rows] == reference[start:start+50]
        assert all(not ({"text", "files", "draft", "content"} & r.model_dump().keys()) for r in rows)
        for node in nodes(plan):
            if node.get("Relation Name") == "outgoing_messages":
                visited = node["Actual Rows"] + node.get("Rows Removed by Filter", 0)
                assert visited * node["Actual Loops"] <= 50, node
            if node["Node Type"] == "Sort":
                assert node["Plans"][0]["Actual Rows"] <= 50
        cursor = {"before_updated_at": rows[-1].updated_at, "before_id": rows[-1].id}
    assert not messages(visible_only=True, limit=50, **cursor)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE outgoing_messages SET state='accepted' WHERE state <> 'accepted'")
    assert not messages(visible_only=True, limit=50)


def test_outbox_only_fetches_large_content_for_page_rows():
    engine = get_engine()

    def toast_accesses():
        with engine.begin() as conn:
            conn.exec_driver_sql("SELECT pg_stat_force_next_flush()")
        with engine.connect() as conn:
            return conn.exec_driver_sql("""
                SELECT coalesce(toast_blks_read, 0) + coalesce(toast_blks_hit, 0)
                FROM pg_statio_user_tables WHERE relid='outgoing_messages'::regclass
            """).scalar_one()

    with engine.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO outgoing_messages(id, revision, state, content, refused, updated_at)
            SELECT md5(i::text)::uuid, i, 'draft',
                   jsonb_build_object('subject', i::text), '[]',
                   '2026-01-01'::timestamptz + i * interval '1 second'
            FROM generate_series(1, 300) i
        """)
        conn.exec_driver_sql("""
            UPDATE outgoing_messages SET content = content || jsonb_build_object(
                'text', (SELECT string_agg(md5(id::text || j::text), '') FROM generate_series(1, 256) j),
                'files', (SELECT jsonb_agg(jsonb_build_object('name', md5(id::text || j::text)))
                          FROM generate_series(1, 80) j))
            WHERE revision <= 250
        """)
        conn.exec_driver_sql("ANALYZE outgoing_messages")
    before = toast_accesses()
    head = messages(visible_only=True, limit=50)
    assert [r.revision for r in head] == list(range(300, 250, -1))
    assert toast_accesses() == before
    large = messages(visible_only=True, limit=50, before_updated_at=head[-1].updated_at, before_id=head[-1].id)
    assert [r.subject for r in large] == [str(i) for i in range(250, 200, -1)]
    assert toast_accesses() > before


def test_outbox_cursor_keeps_microseconds_and_id_ties():
    engine = get_engine()
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO outgoing_messages(id, revision, state, content, refused, updated_at)
            SELECT md5(i::text)::uuid, i,
                   CASE WHEN i>101 THEN 'accepted' ELSE
                       (ARRAY['draft','partial','rejected','unknown'])[1+mod(i,4)] END,
                   jsonb_build_object('subject', i::text), '[]',
                   '2026-01-01'::timestamptz + (i/2)*interval '1 microsecond'
            FROM generate_series(1,501) i
        """)
        expected = conn.exec_driver_sql("""
            SELECT id,updated_at FROM outgoing_messages WHERE state <> 'accepted'
            ORDER BY updated_at DESC,id DESC
        """).all()
    assert len(expected) == 101
    cursor = {}
    seen = []
    for count in (50, 50, 1):
        page = messages(visible_only=True, limit=50, **cursor)
        assert len(page) == count
        seen.extend((row.id, row.updated_at) for row in page)
        cursor = dict(before_updated_at=page[-1].updated_at, before_id=page[-1].id)
    assert seen == expected
    assert seen[-1][1].microsecond == 0
