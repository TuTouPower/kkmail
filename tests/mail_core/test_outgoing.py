import uuid
from email import policy
from email.parser import BytesParser

import pytest

from mail_core.mail.application.outgoing import Draft, build_mail, validate_limit


def draft(**fields):
    return Draft(sender_id=uuid.uuid4(), to='收件人 <alice@example.org>', **fields)


def test_basic_letter_and_cid():
    image = uuid.uuid4()
    letter = draft(subject="中文", text=f'你好\n\n[帮助](https://example.org)\n![插图]({image})')
    mail = build_mail(letter, 'owner@example.org', [(image, 'photo.png', 'image/png', b'img')])
    parsed = BytesParser(policy=policy.default).parsebytes(mail.as_bytes(policy=policy.SMTP))
    assert parsed["Subject"] == "中文"
    assert "https://example.org" in parsed.get_body(('plain',)).get_content()
    html = parsed.get_body(('html',)).get_content()
    assert '<br><br>' in html and 'cid:' in html and 'href="https://example.org"' in html
    assert next(p for p in parsed.walk() if p.get_content_type() == 'image/png').get_payload(decode=True) == b'img'


def test_bad_addresses_and_links():
    for bad in [dict(cc="ALICE@example.org"),dict(bcc="bad"),dict(text="[test](javascript:bad)")]:
        with pytest.raises(ValueError):
            build_mail(draft(**bad), 'owner@example.org', [])


@pytest.mark.parametrize('provider,mb',[('graph',2),('imap',10)])
def test_limit(provider,mb):
    validate_limit(provider, mb * 1048576)
    with pytest.raises(ValueError):
        validate_limit(provider, mb * 1048576 + 1)


def test_outgoing_extends_unified_schema_without_restoring_legacy_queues():
    from mail_core.db import baseline
    from alembic.script import ScriptDirectory

    scripts = ScriptDirectory.from_config(baseline.alembic_config())
    chain = list(scripts.walk_revisions())
    assert scripts.get_heads() == [baseline.CURRENT_HEAD_REVISION]
    assert [r.revision for r in chain] == [
        "20261230_0003", "20261212_0002", "20261204_0001",
    ]
    assert chain[-1].revision == baseline.UNIFIED_BASELINE_REVISION
    tables = set(baseline._baseline_metadata().tables)
    assert tables == baseline.REQUIRED_TABLES
    assert len(tables) == 19
    assert {"account_aliases", "outgoing_messages", "outgoing_files"} <= tables
    assert tables.isdisjoint({"worker_jobs", "outbox", "sync_plans", "sync_targets",
                              "sync_executions", "account_sync_activity", "account_patrol_state", "folder_patrol_status"})


def test_exclamation_before_link_is_preserved_as_punctuation():
    mail = build_mail(draft(text="hi![link](https://example.org)"), "owner@example.org", [])
    assert 'hi!<a href="https://example.org">' in mail.get_body(('html',)).get_content()
