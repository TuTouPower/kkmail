"""t0244 PG integration: baseline+delta aliases, Graph OAuth/delta, atomic upsert, CRUD API."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, text

from mail_core.accounts import oauth_flow
from mail_core.accounts.microsoft_oauth import ALIASES_URI, MAILBOX_URI, MICROSOFT_ME_URI
from mail_core.db.session import get_session_factory
from mail_core.mail.domain.enums import OutboxEventType
from mail_core.mail.storage.account_aliases import upsert_account_aliases
from mail_core.mail.storage.models import Account, AccountAlias, AuthCredential, Folder
from mail_core.providers.base import (
    DeltaChange,
    DeltaPage,
    MetadataPage,
    RemoteMessageMeta,
)
from mail_core.providers.graph import GraphProvider
from mail_core.providers.http import ProviderHttpError
from mail_core.realtime.dispatcher import get_dispatcher
from mail_core.security.credentials import DictCredentialStore, set_credential_store
from mail_core.sync import acquire_lease, apply_metadata_page
from mail_core.sync.delta import apply_delta_page

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

os.environ.setdefault("MAIL_CORE_ALLOW_TEST_PROVIDERS", "1")

NOW = datetime.now(timezone.utc)


def _account_folder(session, *, email: str, role: str = "inbox"):
    acc = Account(email=email, provider="imap")
    session.add(acc)
    session.flush()
    folder = Folder(
        account_id=acc.id,
        remote_id=f"{role}-{uuid.uuid4().hex[:6]}",
        name=role,
        role=role,
    )
    session.add(folder)
    session.flush()
    return acc, folder


def _meta(remote_id: str, **kw) -> RemoteMessageMeta:
    base = dict(
        subject="s",
        from_address="sender@vendor.example",
        from_name=None,
        sort_time=NOW,
        is_read=False,
        has_attachments=False,
        uid=int(remote_id) if remote_id.isdigit() else 1,
    )
    base.update(kw)
    return RemoteMessageMeta(remote_id=remote_id, **base)


def _aliases(session, account_id: uuid.UUID) -> dict[str, str]:
    return {
        row.alias_email: row.source
        for row in session.scalars(
            select(AccountAlias).where(AccountAlias.account_id == account_id)
        ).all()
    }


def _seed_auth():
    Session = get_session_factory()
    with Session() as db:
        if db.get(AuthCredential, "default") is None:
            db.add(AuthCredential(id="default", session_epoch=1))
            db.commit()


def test_baseline_envelope_alias_written_and_shown_in_dto():
    Session = get_session_factory()
    with Session() as session:
        acc, folder = _account_folder(
            session, email=f"base-{uuid.uuid4().hex[:6]}@custom.example"
        )
        lease = acquire_lease(
            session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5)
        )
        page = MetadataPage(
            items=[
                _meta(
                    "11",
                    to_addresses=("other@shop.example",),
                    delivered_to_addresses=("Alias@Custom.Example",),
                )
            ],
            next_cursor={},
            exhausted=True,
        )
        apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.commit()
        assert _aliases(session, acc.id) == {
            "alias@custom.example": "metadata",
            "other@shop.example": "metadata",
        }
        account_id = acc.id

    from mail_core.mail.application.accounts import list_accounts_app

    page = list_accounts_app(limit=500)
    dto = next(a for a in page.accounts if a.id == str(account_id))
    assert dto.recipient_addresses == ["alias@custom.example", "other@shop.example"]


def test_delta_new_alias_emits_account_updated_updates_dto_and_refreshes_last_seen(
    api_client,
):
    Session = get_session_factory()
    dispatcher = get_dispatcher()
    with Session() as session:
        acc, folder = _account_folder(
            session, email=f"delta-{uuid.uuid4().hex[:6]}@custom.example"
        )
        lease = acquire_lease(
            session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5)
        )
        apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=MetadataPage(
                items=[_meta("21", to_addresses=("first@custom.example",))],
                next_cursor={},
                exhausted=True,
            ),
        )
        session.commit()
        account_id = acc.id
        folder_id = folder.id
        fencing = lease.fencing_token

    _, seq_before_delta = dispatcher.bus_head()
    delta_meta = _meta(
        "22",
        to_addresses=("list@vendor.example",),
        delivered_to_addresses=("brand-new@custom.example",),
    )
    with Session() as session:
        apply_delta_page(
            session,
            account_id=account_id,
            folder_id=folder_id,
            fencing_token=fencing,
            page=DeltaPage(
                changes=[DeltaChange(kind="upsert", remote_id="22", meta=delta_meta)],
                next_cursor={},
                exhausted=True,
            ),
        )
        session.commit()
        row = session.scalar(
            select(AccountAlias).where(
                AccountAlias.account_id == account_id,
                AccountAlias.alias_email == "brand-new@custom.example",
            )
        )
        assert row is not None and row.source == "metadata"
        first_seen_before = row.first_seen_at
        last_seen_before = row.last_seen_at
        assert _aliases(session, account_id)["list@vendor.example"] == "metadata"

    events = dispatcher.fetch_since(
        after_seq=seq_before_delta, account_id=str(account_id)
    )
    assert events is not None
    assert any(
        item.event_type == OutboxEventType.ACCOUNT_UPDATED.value
        for _, item in events
    )

    resp = api_client.get("/api/accounts")
    assert resp.status_code == 200
    dto = next(a for a in resp.json()["accounts"] if a["id"] == str(account_id))
    assert dto["recipient_addresses"] == [
        "brand-new@custom.example",
        "first@custom.example",
        "list@vendor.example",
    ]

    # Re-applying the exact same delta must refresh last_seen_at without
    # modifying first_seen_at, duplicating rows, or emitting account.updated.
    _, seq_before_replay = dispatcher.bus_head()
    with Session() as session:
        apply_delta_page(
            session,
            account_id=account_id,
            folder_id=folder_id,
            fencing_token=fencing,
            page=DeltaPage(
                changes=[DeltaChange(kind="upsert", remote_id="22", meta=delta_meta)],
                next_cursor={},
                exhausted=True,
            ),
        )
        session.commit()
        row = session.scalar(
            select(AccountAlias).where(
                AccountAlias.account_id == account_id,
                AccountAlias.alias_email == "brand-new@custom.example",
            )
        )
        assert row is not None
        assert row.first_seen_at == first_seen_before
        assert row.last_seen_at >= last_seen_before
        assert set(_aliases(session, account_id)) == {
            "first@custom.example",
            "brand-new@custom.example",
            "list@vendor.example",
        }
    replay_events = dispatcher.fetch_since(
        after_seq=seq_before_replay, account_id=str(account_id)
    )
    assert replay_events is not None
    assert not any(
        item.event_type == OutboxEventType.ACCOUNT_UPDATED.value
        for _, item in replay_events
    )


def test_sent_and_drafts_folders_never_contribute_aliases_on_baseline_or_delta():
    Session = get_session_factory()
    with Session() as session:
        acc, _inbox = _account_folder(
            session, email=f"sent-{uuid.uuid4().hex[:6]}@custom.example"
        )
        sent = Folder(account_id=acc.id, remote_id="Sent", name="Sent", role="sent")
        drafts = Folder(
            account_id=acc.id, remote_id="Drafts", name="Drafts", role="drafts"
        )
        session.add_all([sent, drafts])
        session.flush()
        lease = acquire_lease(
            session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5)
        )
        for folder, rid in ((sent, "31"), (drafts, "32")):
            apply_metadata_page(
                session,
                account_id=acc.id,
                folder_id=folder.id,
                fencing_token=lease.fencing_token,
                page=MetadataPage(
                    items=[
                        _meta(
                            rid,
                            from_address=acc.email,
                            to_addresses=("external@vendor.example",),
                        )
                    ],
                    next_cursor={},
                    exhausted=True,
                ),
            )
        for folder, rid in ((sent, "33"), (drafts, "34")):
            apply_delta_page(
                session,
                account_id=acc.id,
                folder_id=folder.id,
                fencing_token=lease.fencing_token,
                page=DeltaPage(
                    changes=[
                        DeltaChange(
                            kind="upsert",
                            remote_id=rid,
                            meta=_meta(
                                rid,
                                from_address="thirdparty@vendor.example",
                                delivered_to_addresses=("should-not-leak@custom.example",),
                                to_addresses=("delta-external@vendor.example",),
                            ),
                        )
                    ],
                    next_cursor={},
                    exhausted=True,
                ),
            )
        session.commit()
        assert _aliases(session, acc.id) == {}


def test_mass_mail_noise_filtered_on_baseline():
    Session = get_session_factory()
    with Session() as session:
        acc, folder = _account_folder(
            session, email=f"mass-{uuid.uuid4().hex[:6]}@mail.example"
        )
        lease = acquire_lease(
            session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5)
        )
        strangers = tuple(f"stranger{i}@outside{i}.example" for i in range(9))
        apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=MetadataPage(
                items=[_meta("41", to_addresses=strangers + ("mine@mail.example",))],
                next_cursor={},
                exhausted=True,
            ),
        )
        session.commit()
        assert _aliases(session, acc.id) == {"mine@mail.example": "metadata"}


def test_manual_alias_api_crud_legacy_dirty_slash_and_resurrection(api_client):
    email = f"manual-{uuid.uuid4().hex[:6]}@custom.example"
    created = api_client.post("/api/accounts", json={"email": email, "provider": "memory"})
    assert created.status_code == 200, created.text
    aid = created.json()["id"]

    # Reject malformed, control chars, U+FFFD, domain slash, and primary email.
    for bad in ("not-an-email", email, "a\x00b@custom.example", "\ufffd@custom.example", "a@b/c.com"):
        assert api_client.post(f"/api/accounts/{aid}/aliases", json={"alias": bad}).status_code == 422

    unknown = str(uuid.uuid4())
    assert api_client.post(f"/api/accounts/{unknown}/aliases", json={"alias": "a@custom.example"}).status_code == 404

    added = api_client.post(f"/api/accounts/{aid}/aliases", json={"alias": "Alias@Custom.Example"})
    assert added.status_code == 200, added.text
    assert added.json()["recipient_addresses"] == ["alias@custom.example"]

    # Repeated upsert preserves source='manual' without unique constraint errors.
    dup = api_client.post(f"/api/accounts/{aid}/aliases", json={"alias": "alias@custom.example"})
    assert dup.status_code == 200
    assert dup.json()["recipient_addresses"] == ["alias@custom.example"]

    # Valid local-part slash alias can be added and deleted via :path route.
    slash = api_client.post(f"/api/accounts/{aid}/aliases", json={"alias": "a/b@custom.example"})
    assert slash.status_code == 200, slash.text
    assert "a/b@custom.example" in slash.json()["recipient_addresses"]
    del_slash = api_client.delete(f"/api/accounts/{aid}/aliases/a/b@custom.example")
    assert del_slash.status_code == 200, del_slash.text
    assert "a/b@custom.example" not in del_slash.json()["recipient_addresses"]

    Session = get_session_factory()
    with Session() as session:
        rows = session.scalars(
            select(AccountAlias).where(AccountAlias.account_id == uuid.UUID(aid))
        ).all()
        assert len(rows) == 1 and rows[0].source == "manual"
        # Seed a legacy un-normalized row (as migrated from 20261212_0002).
        session.add(
            AccountAlias(
                account_id=uuid.UUID(aid),
                alias_email=' "Legacy Name" <Legacy@Custom.Example> ',
                source="legacy_recipient_addresses",
            )
        )
        session.commit()

    del_legacy = api_client.delete(f"/api/accounts/{aid}/aliases/legacy@custom.example")
    assert del_legacy.status_code == 200, del_legacy.text
    assert "legacy@custom.example" not in del_legacy.json()["recipient_addresses"]

    deleted = api_client.delete(f"/api/accounts/{aid}/aliases/alias@custom.example")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["recipient_addresses"] == []
    assert api_client.delete(f"/api/accounts/{aid}/aliases/alias@custom.example").status_code == 404

    # Direct delete is resurrectable: a later inbound sync re-discovers it.
    with Session() as session:
        acc = session.get(Account, uuid.UUID(aid))
        folder = Folder(account_id=acc.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        lease = acquire_lease(session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5))
        apply_metadata_page(
            session, account_id=acc.id, folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=MetadataPage(
                items=[_meta("51", delivered_to_addresses=("alias@custom.example",))],
                next_cursor={}, exhausted=True,
            ),
        )
        session.commit()
        assert _aliases(session, acc.id) == {"alias@custom.example": "metadata"}


def test_atomic_upsert_preserves_source_and_returns_inserted_only():
    Session = get_session_factory()
    with Session() as session:
        acc, _ = _account_folder(
            session, email=f"atomic-{uuid.uuid4().hex[:6]}@custom.example"
        )
        first = upsert_account_aliases(
            session, account_id=acc.id, aliases=["a@custom.example"], source="manual"
        )
        assert first.cleaned == ["a@custom.example"]
        assert first.inserted == ["a@custom.example"]
        second = upsert_account_aliases(
            session,
            account_id=acc.id,
            aliases=["a@custom.example", "b@custom.example"],
            source="metadata",
        )
        assert second.cleaned == ["a@custom.example", "b@custom.example"]
        assert second.inserted == ["b@custom.example"]
        assert _aliases(session, acc.id) == {
            "a@custom.example": "manual",
            "b@custom.example": "metadata",
        }


def test_graph_oauth_create_reauthorize_and_redirect_persist_static_aliases(
    api_client, monkeypatch
):
    from mail_core.accounts.service import SIDEBAR_LAYOUT_LOCK_ID

    _seed_auth()
    monkeypatch.setenv("MAIL_CORE_PUBLIC_ORIGIN", "https://mail.example.test")
    scope = "https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/User.Read"
    Session = get_session_factory()

    def _advisory_lock_held() -> bool:
        with Session() as db:
            cnt = db.scalar(
                text(
                    "SELECT count(*) FROM pg_locks "
                    "WHERE locktype = 'advisory' AND objsubid = 1 "
                    "AND classid = :class_id AND objid = :obj_id"
                ),
                {
                    "class_id": (SIDEBAR_LAYOUT_LOCK_ID >> 32) & 0xFFFFFFFF,
                    "obj_id": SIDEBAR_LAYOUT_LOCK_ID & 0xFFFFFFFF,
                },
            )
            return bool(cnt)

    # 1. Org account via PKCE OAuth create + reauthorize (plus lock check).
    org_email = f"org-{uuid.uuid4().hex[:6]}@contoso.com"
    lock_observations: list[bool] = []
    alias_payload = {
        "mail": org_email,
        "userPrincipalName": org_email,
        "otherMails": ["Org.Other@Example.net"],
        "proxyAddresses": [
            f"SMTP:{org_email}",
            "smtp:org.sales@contoso.com",
            "sip:ignored@contoso.com",
        ],
    }

    def org_profile_get(url: str, _tok: str):
        if url == ALIASES_URI:
            lock_observations.append(_advisory_lock_held())
            return alias_payload
        if url == MAILBOX_URI:
            return {"id": "inbox"}
        return {"id": "ms-org-1", "mail": org_email}

    oauth_flow.set_oauth_http_hooks(
        token_post=lambda _url, _form: {
            "access_token": "org-tok",
            "refresh_token": "org-ref",
            "scope": scope,
            "expires_in": 3600,
        },
        profile_get=org_profile_get,
    )
    started = api_client.post(
        "/api/accounts/oauth/start",
        json={
            "provider": "microsoft",
            "client_id": "own-client",
            "client_secret": "own-secret",
        },
    )
    assert started.status_code == 200, started.text
    state = parse_qs(urlsplit(started.json()["auth_url"]).query)["state"][0]
    cb = api_client.get(f"/api/accounts/oauth/callback/microsoft?state={state}&code=c1")
    assert cb.status_code == 200, cb.text

    created = api_client.post(
        "/api/accounts",
        json={"provider": "graph", "oauth_flow_id": started.json()["flow_id"]},
    )
    assert created.status_code == 200, created.text
    org_id = created.json()["id"]
    assert created.json()["recipient_addresses"] == [
        "org.other@example.net",
        "org.sales@contoso.com",
    ]
    assert lock_observations == [False]
    with Session() as db:
        assert _aliases(db, uuid.UUID(org_id)) == {
            "org.other@example.net": "provider",
            "org.sales@contoso.com": "provider",
        }

    # Reauthorize adds a newly provisioned proxyAddress with source='provider'.
    alias_payload["proxyAddresses"].append("smtp:org.support@contoso.com")
    reauth_start = api_client.post(
        "/api/accounts/oauth/start",
        json={
            "provider": "microsoft",
            "intent": "reauthorize",
            "account_id": org_id,
            "client_id": "own-client",
            "client_secret": "own-secret",
        },
    )
    assert reauth_start.status_code == 200, reauth_start.text
    r_state = parse_qs(urlsplit(reauth_start.json()["auth_url"]).query)["state"][0]
    assert api_client.get(
        f"/api/accounts/oauth/callback/microsoft?state={r_state}&code=c2"
    ).status_code == 200
    reauthed = api_client.patch(
        f"/api/accounts/{org_id}",
        json={"oauth_flow_id": reauth_start.json()["flow_id"]},
    )
    assert reauthed.status_code == 200, reauthed.text
    assert "org.support@contoso.com" in reauthed.json()["recipient_addresses"]
    assert lock_observations == [False, False]

    # 2. Personal consumer account: ALIASES_URI returning HTTP 400 degrades silently.
    personal_email = f"pers-{uuid.uuid4().hex[:6]}@outlook.com"

    def personal_profile_get(url: str, _tok: str):
        if url == ALIASES_URI:
            raise ProviderHttpError("Bad Request", status=400, body=b'{"error":{"code":"BadRequest"}}')
        if url == MAILBOX_URI:
            return {"id": "inbox"}
        return {"id": "ms-pers-1", "mail": personal_email}

    oauth_flow.set_oauth_http_hooks(
        token_post=lambda _url, _form: {
            "access_token": "pers-tok",
            "refresh_token": "pers-ref",
            "scope": scope,
            "expires_in": 3600,
        },
        profile_get=personal_profile_get,
    )
    p_start = api_client.post(
        "/api/accounts/oauth/start",
        json={
            "provider": "microsoft",
            "client_id": "own-client",
            "client_secret": "own-secret",
        },
    )
    assert p_start.status_code == 200
    p_state = parse_qs(urlsplit(p_start.json()["auth_url"]).query)["state"][0]
    assert api_client.get(
        f"/api/accounts/oauth/callback/microsoft?state={p_state}&code=c3"
    ).status_code == 200
    p_created = api_client.post(
        "/api/accounts",
        json={"provider": "graph", "oauth_flow_id": p_start.json()["flow_id"]},
    )
    assert p_created.status_code == 200, p_created.text
    assert p_created.json()["recipient_addresses"] == []

    # 3. Simplified redirect-URL exchange (both create and existing-account update).
    simp_email = f"simp-{uuid.uuid4().hex[:6]}@contoso.com"
    simp_aliases = ["smtp:simp.one@contoso.com"]

    def simp_profile_get(url: str, _tok: str):
        if url == ALIASES_URI:
            lock_observations.append(_advisory_lock_held())
            return {"mail": simp_email, "proxyAddresses": list(simp_aliases)}
        if url == MAILBOX_URI:
            return {"id": "inbox"}
        return {"id": "ms-simp-1", "mail": simp_email}

    oauth_flow.set_oauth_http_hooks(
        token_post=lambda _url, _form: {
            "access_token": "simp-tok",
            "refresh_token": "simp-ref",
            "scope": scope,
            "expires_in": 3600,
        },
        profile_get=simp_profile_get,
    )
    s_create = api_client.post(
        "/api/accounts/oauth/exchange-redirect-url",
        json={"redirected_url": "http://localhost:8080/?code=s1"},
    )
    assert s_create.status_code == 200, s_create.text
    assert s_create.json()["recipient_addresses"] == ["simp.one@contoso.com"]

    simp_aliases.append("smtp:simp.two@contoso.com")
    s_update = api_client.post(
        "/api/accounts/oauth/exchange-redirect-url",
        json={"redirected_url": "http://localhost:8080/?code=s2"},
    )
    assert s_update.status_code == 200, s_update.text
    assert s_update.json()["id"] == s_create.json()["id"]
    assert s_update.json()["recipient_addresses"] == [
        "simp.one@contoso.com",
        "simp.two@contoso.com",
    ]
    assert lock_observations == [False, False, False, False]


def test_graph_provider_inbound_metadata_and_delta_extract_aliases():
    store = DictCredentialStore()
    ref = f"test:graph-{uuid.uuid4().hex[:6]}"
    store.put(ref, {"access_token": "tok"})
    set_credential_store(store)

    primary = f"guser-{uuid.uuid4().hex[:6]}@custom.example"
    strangers = [{"emailAddress": {"address": f"s{i}@outside{i}.example"}} for i in range(6)]

    def fake_transport(_method: str, path: str, _params: dict):
        if "/messages/delta" in path:
            return {
                "value": [
                    {
                        "id": "g-delta-1",
                        "subject": "delta mail",
                        "from": {"emailAddress": {"address": "sender@vendor.example"}},
                        "receivedDateTime": "2026-12-13T01:00:00Z",
                        "toRecipients": [{"emailAddress": {"address": "list@vendor.example"}}],
                        "ccRecipients": [],
                        "delivered_to_addresses": ["graph-env@custom.example"],
                    },
                    {
                        "id": "g-delta-mass",
                        "subject": "mass mail",
                        "from": {"emailAddress": {"address": "blast@vendor.example"}},
                        "receivedDateTime": "2026-12-13T01:01:00Z",
                        "toRecipients": strangers + [{"emailAddress": {"address": "graph-mass@custom.example"}}],
                    },
                ],
                "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?$deltatoken=d2",
            }
        return {
            "value": [
                {
                    "id": "g-base-1",
                    "subject": "base mail",
                    "from": {"emailAddress": {"address": "sender@vendor.example"}},
                    "receivedDateTime": "2026-12-13T00:00:00Z",
                    "toRecipients": [{"emailAddress": {"address": "graph-base@custom.example"}}],
                    "ccRecipients": [{"emailAddress": {"address": "cc-one@custom.example"}}],
                }
            ]
        }

    provider = GraphProvider(credential_ref=ref, transport=fake_transport)
    Session = get_session_factory()
    dispatcher = get_dispatcher()
    with Session() as session:
        acc = Account(email=primary, provider="graph", credential_ref=ref)
        session.add(acc)
        session.flush()
        inbox = Folder(account_id=acc.id, remote_id="inbox-id", name="Inbox", role="inbox")
        sent = Folder(account_id=acc.id, remote_id="sent-id", name="Sent", role="sent")
        session.add_all([inbox, sent])
        session.flush()
        lease = acquire_lease(
            session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5)
        )
        meta_page = provider.fetch_metadata_page("inbox-id", {})
        apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=meta_page,
        )
        session.commit()
        assert _aliases(session, acc.id) == {
            "graph-base@custom.example": "metadata",
            "cc-one@custom.example": "metadata",
        }
        account_id = acc.id
        inbox_id = inbox.id
        fencing = lease.fencing_token

    _, seq_before_delta = dispatcher.bus_head()
    delta_page = provider.delta_changes("inbox-id", {})
    with Session() as session:
        apply_delta_page(
            session,
            account_id=account_id,
            folder_id=inbox_id,
            fencing_token=fencing,
            page=delta_page,
        )
        session.commit()
        aliases = _aliases(session, account_id)
        assert aliases == {
            "graph-base@custom.example": "metadata",
            "cc-one@custom.example": "metadata",
            "graph-env@custom.example": "metadata",
            "list@vendor.example": "metadata",
            "graph-mass@custom.example": "metadata",
        }
    events = dispatcher.fetch_since(after_seq=seq_before_delta, account_id=str(account_id))
    assert events is not None
    assert any(
        item.event_type == OutboxEventType.ACCOUNT_UPDATED.value
        for _, item in events
    )
