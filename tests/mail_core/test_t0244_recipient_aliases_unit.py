"""t0244 收件别名纯逻辑：归一化、统一提取、Graph 静态别名提取、IMAP 报头解析。"""

from __future__ import annotations

from mail_core.mail.domain.recipient_aliases import (
    extract_message_aliases,
    extract_provider_aliases,
    normalize_addr_spec,
    parse_address_list,
)
from mail_core.providers.imap import _parse_message_meta_from_fetch


def _extract(**kw):
    base = dict(
        primary_email="alice@custom.example",
        from_address="sender@vendor.example",
        to_addresses=(),
        cc_addresses=(),
        delivered_to_addresses=(),
        folder_role="inbox",
    )
    base.update(kw)
    return extract_message_aliases(**base)


def test_normalize_strips_display_name_quotes_and_case():
    assert normalize_addr_spec(' "Doe, Jane" <Jane.Doe@Shop.Example> ') == "jane.doe@shop.example"
    assert normalize_addr_spec({"address": "Ops@Example.COM", "name": "Ops"}) == "ops@example.com"
    assert normalize_addr_spec("plain@example.com") == "plain@example.com"
    assert normalize_addr_spec("<wrap@example.com>") == "wrap@example.com"


def test_normalize_rejects_malformed():
    assert normalize_addr_spec("malformed recipient") is None
    assert normalize_addr_spec("no-at-sign") is None
    assert normalize_addr_spec("two@@example.com") is None
    assert normalize_addr_spec("@example.com") is None
    assert normalize_addr_spec("local@") is None
    assert normalize_addr_spec("") is None
    assert normalize_addr_spec(None) is None
    assert normalize_addr_spec("a\x00b@example.com") is None
    assert normalize_addr_spec("a\x1fb@example.com") is None
    assert normalize_addr_spec("a\x7fb@example.com") is None
    assert normalize_addr_spec("\ufffd@example.com") is None
    assert normalize_addr_spec("a@b/c.com") is None
    assert normalize_addr_spec("a@b?c.com") is None
    assert normalize_addr_spec("a/b@example.com") == "a/b@example.com"


def test_parse_list_flattens_header_strings_and_dicts():
    out = parse_address_list(
        ['"Doe, Jane" <jane@example.test>, ops@example.test', {"address": "Boss@Example.test"}, "junk"]
    )
    assert out == ["jane@example.test", "ops@example.test", "boss@example.test"]


def test_envelope_priority_and_single_to_supplement():
    out = _extract(
        to_addresses=("other@shop.example",),
        delivered_to_addresses=("Alias@Custom.Example",),
    )
    assert out == ["alias@custom.example", "other@shop.example"]


def test_envelope_only_primary_falls_back_to_to():
    out = _extract(
        to_addresses=("alias@custom.example",),
        delivered_to_addresses=("alice@custom.example",),
    )
    assert out == ["alias@custom.example"]


def test_sent_and_drafts_roles_never_extract():
    for role in ("sent", "drafts"):
        assert _extract(folder_role=role, to_addresses=("x@vendor.example",)) == []
        assert (
            _extract(folder_role=role, delivered_to_addresses=("a@custom.example",)) == []
        )


def test_self_sent_without_envelope_skips_to_but_envelope_wins():
    assert _extract(from_address="Alice <alice@custom.example>", to_addresses=("bob@vendor.example",)) == []
    out = _extract(
        from_address="alice@custom.example",
        to_addresses=("bob@vendor.example",),
        delivered_to_addresses=("alias@custom.example",),
    )
    assert out == ["alias@custom.example", "bob@vendor.example"]


def test_small_recipient_set_includes_to_and_cc_and_excludes_primary():
    out = _extract(
        to_addresses=("alice@custom.example", "alias@custom.example"),
        cc_addresses=("ops@vendor.example",),
    )
    assert out == ["alias@custom.example", "ops@vendor.example"]


def test_mass_mail_filters_external_strangers_keeps_same_domain_and_variants():
    strangers = tuple(f"stranger{i}@outside{i}.example" for i in range(8))
    out = _extract(
        primary_email="alice@mail.example",
        to_addresses=strangers + ("carol@mail.example", "alice+news@mail.example"),
        cc_addresses=("dave@elsewhere.example",),
    )
    assert "carol@mail.example" in out
    assert "alice+news@mail.example" in out
    assert not any("outside" in a or "elsewhere" in a for a in out)


def test_mass_gmail_dot_and_tag_variants_kept_other_gmail_user_dropped():
    out = _extract(
        primary_email="f.eng@gmail.com",
        to_addresses=tuple(f"user{i}@gmail.com" for i in range(6))
        + ("feng@googlemail.com", "f.e.n.g+shop@gmail.com"),
    )
    assert out == ["feng@googlemail.com", "f.e.n.g+shop@gmail.com"]


def test_provider_aliases_org_profile_extracts_smtp_only():
    profile = {
        "mail": "alice@contoso.com",
        "userPrincipalName": "alice@contoso.com",
        "otherMails": ["Alice.Second@Example.net"],
        "proxyAddresses": ["SMTP:alice@contoso.com", "smtp:alice.sales@contoso.com", "sip:alice@contoso.com"],
    }
    assert extract_provider_aliases(profile, "alice@contoso.com") == [
        "alice.sales@contoso.com",
        "alice.second@example.net",
    ]


def test_provider_aliases_personal_profile_missing_fields_degrades():
    assert extract_provider_aliases({}, "alice@outlook.com") == []
    assert extract_provider_aliases({"mail": "alice@outlook.com"}, "alice@outlook.com") == []
    profile = {"userPrincipalName": "alice.alt@outlook.com"}
    assert extract_provider_aliases(profile, "alice@outlook.com") == ["alice.alt@outlook.com"]


def test_fetch_provider_aliases_never_raises_on_http_error_or_omission():
    from mail_core.accounts.microsoft_oauth import fetch_provider_aliases
    from mail_core.providers.http import ProviderHttpError

    def boom(url, token):
        raise ProviderHttpError("Bad Request", status=400, body=b'{"error":{"code":"BadRequest"}}')

    assert fetch_provider_aliases("tok", primary_email="a@outlook.com", profile_get=boom) == []

    def personal(url, token):
        return {"mail": "a@outlook.com", "userPrincipalName": "a@outlook.com"}

    assert fetch_provider_aliases("tok", primary_email="a@outlook.com", profile_get=personal) == []

    def org(url, token):
        return {"proxyAddresses": ["smtp:alias@contoso.com"]}

    assert fetch_provider_aliases("tok", primary_email="a@contoso.com", profile_get=org) == [
        "alias@contoso.com"
    ]


def _meta_from_header_bytes(header_b: bytes):
    meta = _parse_message_meta_from_fetch(
        (b"* 1 FETCH (UID 42 FLAGS (\\Seen) BODY[HEADER] {10}\r\n", header_b),
        uid_fallback=42,
        folder_remote_id="INBOX",
        uidvalidity=7,
    )
    assert meta is not None
    return meta


def test_imap_meta_parses_delivery_envelope_headers():
    header_b = (
        b"From: Sender <sender@vendor.example>\r\n"
        b"To: list@googlegroups.example\r\n"
        b"Cc: ops@vendor.example\r\n"
        b"Delivered-To: alias@custom.example\r\n"
        b"X-Original-To: real@custom.example\r\n"
        b"Envelope-To: env@custom.example\r\n"
        b"X-Forwarded-To: fwd@custom.example\r\n"
        b"In-Reply-To: <parent@vendor.example>\r\n"
        b"References: <root@vendor.example>\r\n"
        b"Subject: hi\r\nMessage-ID: <m1@vendor.example>\r\n\r\n"
    )
    meta = _meta_from_header_bytes(header_b)
    assert set(meta.delivered_to_addresses) == {
        "alias@custom.example",
        "real@custom.example",
        "env@custom.example",
        "fwd@custom.example",
    }
    assert meta.to_addresses == ("list@googlegroups.example",)
    assert meta.cc_addresses == ("ops@vendor.example",)
    assert meta.in_reply_to is None
    assert meta.references is None


def test_imap_meta_envelope_tolerates_bad_bytes_in_other_header():
    header_b = (
        b"From: Sender <sender@vendor.example>\r\n"
        b"To: alias@custom.example, \xff\xfe-bad@custom.example\r\n"
        b"Cc: \xff\xfe-cc@custom.example, goodcc@custom.example\r\n"
        b"X-Original-To: \xff\xfe-not-an-address\r\n"
        b"Delivered-To: good@custom.example\r\n"
        b"Subject: hi\r\n\r\n"
    )
    meta = _meta_from_header_bytes(header_b)
    assert meta.to_addresses == ("alias@custom.example",)
    assert meta.cc_addresses == ("goodcc@custom.example",)
    assert "good@custom.example" in meta.delivered_to_addresses
    assert all("�" not in a for a in meta.delivered_to_addresses)



def test_fetch_provider_aliases_uses_oauth_http_hooks_when_profile_get_omitted():
    from mail_core.accounts import oauth_flow
    from mail_core.accounts.microsoft_oauth import ALIASES_URI, fetch_provider_aliases

    seen = []
    oauth_flow.set_oauth_http_hooks(
        profile_get=lambda url, _tok: (
            seen.append(url),
            {"proxyAddresses": ["smtp:hooked@contoso.com"]},
        )[1]
    )
    assert fetch_provider_aliases("tok", primary_email="a@contoso.com") == [
        "hooked@contoso.com"
    ]
    assert seen == [ALIASES_URI]
