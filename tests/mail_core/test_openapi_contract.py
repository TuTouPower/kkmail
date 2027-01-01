"""OpenAPI schema must stay committed and match the live FastAPI app.

Local gate (no GitHub Actions): run this test after changing response_model / routes.
Then regenerate frontend types: `scripts/gen-openapi.sh` or `cd frontend && npm run openapi:gen`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OPENAPI_PATH = ROOT / "schemas" / "openapi.json"


def _canonical(schema: dict) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


@pytest.fixture(scope="module", autouse=True)
def _minimal_env_for_openapi():
    os.environ.setdefault("MAIL_CORE_SECRET_KEY", "openapi-test-placeholder-" + ("x" * 32))
    os.environ.setdefault("MAIL_CORE_BLOB_KEY_V1", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    os.environ.setdefault("MAIL_CORE_BLOB_ACTIVE_VERSION", "1")


def test_committed_openapi_json_matches_app():
    from mail_core.api.app import app

    live = app.openapi()
    assert OPENAPI_PATH.is_file(), f"missing {OPENAPI_PATH}; run scripts/export_openapi.py"
    committed = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    assert _canonical(live) == _canonical(committed), (
        "schemas/openapi.json drifted from mail_core.api.app:app.openapi(); "
        "run: python scripts/export_openapi.py && (cd src/frontend && npm run openapi:gen)"
    )


def test_export_openapi_check_cli_passes():
    """Same check via the export script --check (what developers run by hand)."""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_openapi.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_storage_overview_contract_excludes_disk_usage():
    schema = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    components = schema["components"]["schemas"]
    props = components["StorageOverview"]["properties"]
    assert set(props) == {"logical", "unique", "saved", "drafts", "outbox", "accounts"}
    assert "disk" not in props
    assert "DiskUsage" not in components


def test_openapi_documents_core_mail_and_account_routes():
    schema = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    paths = schema["paths"]
    for path in (
        "/api/mail/inbox",
        "/api/mail/search",
        "/api/mail/messages/{message_id}",
        "/api/accounts",
        "/api/groups",
        "/api/auth/login",
        "/health",
    ):
        assert path in paths, f"expected path {path} in OpenAPI"
    schemas = schema["components"]["schemas"]
    for name in ("MessageOut", "PageOut", "MessageDetailOut", "AccountOut", "MutationOut"):
        assert name in schemas, f"expected schema {name}"


def test_unknown_message_date_fields_include_null_in_openapi():
    from mail_core.api.app import app

    schemas = app.openapi()["components"]["schemas"]
    for schema_name, field_name in (
        ("MessageOut", "sort_time"),
        ("MessageDetailOut", "date"),
        ("MessageDetailOut", "is_archived"),
    ):
        branches = schemas[schema_name]["properties"][field_name]["anyOf"]
        assert {"type": "null"} in branches, f"{schema_name}.{field_name} must allow null"


def test_a121_events_declares_503_capacity_response():
    """A121: /api/events returns 503 JSON when the SSE connection cap is
    hit; the route must declare it so generated clients know the shape."""
    from mail_core.api.app import app

    live = app.openapi()
    responses = live["paths"]["/api/events"]["get"]["responses"]
    assert "503" in responses, "stream_events must declare its 503 response"
    schema_ref = responses["503"]["content"]["application/json"]["schema"]["$ref"]
    model = live["components"]["schemas"][schema_ref.rsplit("/", 1)[-1]]
    assert set(model["properties"]) == {"detail", "max"}
    committed = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    assert "503" in committed["paths"]["/api/events"]["get"]["responses"]
