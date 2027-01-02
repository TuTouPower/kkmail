"""User interface preference API and storage tests."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import delete, select

from mail_core.accounts.preferences import (
    PREFERENCES_SETTING_KEY,
    UiPreferences,
    UiPreferencesPatch,
)
from mail_core.api.app import app
from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import AppSetting
from tests.mail_core.conftest import TEST_API_KEY, TEST_LOGIN_PASSWORD

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _clear_preferences() -> None:
    Session = get_session_factory()
    with Session.begin() as session:
        session.execute(
            delete(AppSetting).where(AppSetting.key == PREFERENCES_SETTING_KEY)
        )


@pytest.fixture(autouse=True)
def _isolate_preferences():
    _clear_preferences()
    yield
    _clear_preferences()


def _api_client() -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {TEST_API_KEY}"})


def _session_client() -> TestClient:
    client = TestClient(app)
    login = client.post("/api/auth/login", json={"password": TEST_LOGIN_PASSWORD})
    assert login.status_code == 200, login.text
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    return client


def test_preference_schema_validation_rejects_bad_shapes():
    defaults = UiPreferences()
    assert defaults.hide_codes is True
    assert defaults.theme == "system"
    assert defaults.sidebar_sections.all_accounts is True

    with pytest.raises(ValidationError):
        UiPreferences(theme="neon")
    with pytest.raises(ValidationError):
        UiPreferences(sidebar_width=999)
    with pytest.raises(ValidationError):
        UiPreferences(extra_field=True)
    with pytest.raises(ValidationError):
        UiPreferencesPatch(theme=None)
    with pytest.raises(ValidationError):
        UiPreferencesPatch(theme="neon")
    with pytest.raises(ValidationError):
        UiPreferencesPatch(sidebar_sections={"all_accounts": None})
    with pytest.raises(ValidationError):
        UiPreferencesPatch(expanded_sidebar_groups=["x" * 129])
    assert UiPreferencesPatch(ui_reference_shortcut=None).model_fields_set == {
        "ui_reference_shortcut"
    }


def test_preferences_require_auth_and_csrf():
    anonymous = TestClient(app)
    assert anonymous.get("/api/preferences").status_code == 401
    assert anonymous.patch("/api/preferences", json={"preferences": {}}).status_code == 401

    session = TestClient(app)
    login = session.post("/api/auth/login", json={"password": TEST_LOGIN_PASSWORD})
    assert login.status_code == 200
    assert session.get("/api/preferences").status_code == 200
    missing = session.patch("/api/preferences", json={"preferences": {"theme": "dark"}})
    assert missing.status_code == 403
    assert missing.json()["detail"]["csrf_error"] is True
    wrong = session.patch(
        "/api/preferences",
        json={"preferences": {"theme": "dark"}},
        headers={"X-CSRF-Token": "wrong"},
    )
    assert wrong.status_code == 403
    ok = session.patch(
        "/api/preferences",
        json={"preferences": {"theme": "dark"}},
        headers={"X-CSRF-Token": login.json()["csrf_token"]},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["preferences"]["theme"] == "dark"


def test_preferences_partial_merge_and_one_time_migration():
    api = _api_client()
    initial = api.get("/api/preferences")
    assert initial.status_code == 200
    body = initial.json()
    assert body["initialized"] is False
    assert body["preferences"]["hide_codes"] is True
    assert body["preferences"]["theme"] == "system"

    updated = api.patch(
        "/api/preferences",
        json={
            "preferences": {
                "hide_codes": False,
                "theme": "dark",
                "sidebar_width": 320,
                "sidebar_sections": {"all_accounts": False},
                "expanded_sidebar_categories": ["all:inbox"],
                "ui_reference_shortcut": {
                    "code": "Period",
                    "ctrl": True,
                    "meta": False,
                    "shift": True,
                    "alt": False,
                },
            }
        },
    )
    assert updated.status_code == 200, updated.text
    prefs = updated.json()["preferences"]
    assert updated.json()["initialized"] is True
    assert prefs["hide_codes"] is False
    assert prefs["theme"] == "dark"
    assert prefs["sidebar_width"] == 320
    assert prefs["list_width"] == 360
    assert prefs["sidebar_sections"] == {"all_accounts": False, "account_list": True}
    assert prefs["expanded_sidebar_categories"] == ["all:inbox"]
    assert prefs["ui_reference_shortcut"]["code"] == "Period"

    second = api.patch(
        "/api/preferences",
        json={"preferences": {"list_width": 480, "ui_reference_shortcut": None}},
    )
    assert second.status_code == 200
    prefs = second.json()["preferences"]
    assert prefs["list_width"] == 480
    assert prefs["ui_reference_shortcut"] is None
    assert prefs["hide_codes"] is False
    assert prefs["theme"] == "dark"

    migration = api.patch(
        "/api/preferences",
        json={"preferences": {"theme": "light"}, "only_if_uninitialized": True},
    )
    assert migration.status_code == 200
    assert migration.json()["preferences"]["theme"] == "dark"

    _clear_preferences()
    migrated = api.patch(
        "/api/preferences",
        json={
            "preferences": {"theme": "light", "hide_codes": False, "sort_newest": False},
            "only_if_uninitialized": True,
        },
    )
    assert migrated.status_code == 200
    assert migrated.json()["initialized"] is True
    assert migrated.json()["preferences"]["theme"] == "light"
    assert migrated.json()["preferences"]["hide_codes"] is False
    assert migrated.json()["preferences"]["sort_newest"] is False

    again = api.patch(
        "/api/preferences",
        json={"preferences": {"theme": "dark"}, "only_if_uninitialized": True},
    )
    assert again.status_code == 200
    assert again.json()["preferences"]["theme"] == "light"


@pytest.mark.parametrize(
    "payload",
    [
        {"preferences": {"theme": "neon"}},
        {"preferences": {"theme": None}},
        {"preferences": {"sidebar_width": 999}},
        {"preferences": {"list_width": "wide"}},
        {"preferences": {"expanded_sidebar_groups": ["x" * 129]}},
        {"preferences": {"expanded_sidebar_groups": ["g"] * 1001}},
        {"preferences": {"ui_reference_shortcut": {"code": ""}}},
        {"preferences": {"sidebar_sections": {"all_accounts": None}}},
        {"preferences": {"unknown": True}},
        {"preferences": {"theme": "light", "sidebar_width": 999}},
        {"preferences": {"hide_codes": False, "sidebar_sections": {"all_accounts": None}}},
        {"preferences": {}, "unexpected": True},
    ],
)
def test_preferences_reject_invalid_payload_without_partial_writes(payload):
    api = _api_client()
    before = api.patch(
        "/api/preferences",
        json={"preferences": {"theme": "dark", "sidebar_width": 300}},
    )
    assert before.status_code == 200
    invalid = api.patch("/api/preferences", json=payload)
    assert invalid.status_code == 422, invalid.text
    current = api.get("/api/preferences").json()["preferences"]
    assert current["theme"] == "dark"
    assert current["sidebar_width"] == 300
    assert current["hide_codes"] is True


@pytest.mark.parametrize("stored", ["{not-json", '{"theme": "neon"}', '{"sidebar_width": 999}'])
def test_invalid_stored_preferences_fall_back_and_existing_settings_stay_working(stored):
    Session = get_session_factory()
    with Session.begin() as session:
        session.add(AppSetting(key=PREFERENCES_SETTING_KEY, value=stored))
    api = _api_client()
    get = api.get("/api/preferences")
    assert get.status_code == 200
    assert get.json()["initialized"] is True
    assert get.json()["preferences"]["theme"] == "system"
    repaired = api.patch("/api/preferences", json={"preferences": {"theme": "light"}})
    assert repaired.status_code == 200
    assert repaired.json()["preferences"]["theme"] == "light"

    settings = api.put(
        "/api/settings",
        json={"settings": {"app_timezone": "Asia/Shanghai", "mail_fetch_timeout_seconds": "40"}},
    )
    assert settings.status_code == 200, settings.text
    settings_get = api.get("/api/settings")
    assert settings_get.status_code == 200
    assert settings_get.json()["settings"]["app_timezone"] == "Asia/Shanghai"
    assert settings_get.json()["settings"]["mail_fetch_timeout_seconds"] == "40"
    current = api.get("/api/preferences").json()["preferences"]
    assert current["theme"] == "light"
    with Session() as session:
        row = session.scalar(
            select(AppSetting).where(AppSetting.key == PREFERENCES_SETTING_KEY)
        )
        assert row is not None


def test_concurrent_partial_updates_merge_without_clobbering():
    api = _api_client()
    assert api.patch("/api/preferences", json={"preferences": {}}).status_code == 200

    def apply(payload):
        return _api_client().patch("/api/preferences", json={"preferences": payload})

    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(apply, [
            {"theme": "dark"},
            {"sidebar_width": 320},
            {"expanded_sidebar_categories": ["all:inbox"]},
        ]))
    assert all(response.status_code == 200 for response in responses)
    current = _api_client().get("/api/preferences").json()["preferences"]
    assert current["theme"] == "dark"
    assert current["sidebar_width"] == 320
    assert current["expanded_sidebar_categories"] == ["all:inbox"]

    _clear_preferences()

    def migrate(theme):
        return _api_client().patch(
            "/api/preferences",
            json={
                "preferences": {"theme": theme, "hide_codes": False},
                "only_if_uninitialized": True,
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        migration_results = list(pool.map(migrate, ["light", "dark"]))
    assert all(response.status_code == 200 for response in migration_results)
    winner = _api_client().get("/api/preferences").json()["preferences"]
    assert winner["theme"] in {"light", "dark"}
    assert winner["hide_codes"] is False
    assert len({result.json()["preferences"]["theme"] for result in migration_results}) == 1
