"""Direct unit coverage for the deploy-time SPA byte comparison (t0247)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import spa_verify  # noqa: E402

INDEX_PATH = "/app/frontend/dist/index.html"
INDEX = (
    b'<!doctype html><html><head>'
    b'<script type="module" src="/assets/app.js"></script>'
    b'<link rel="stylesheet" href="/assets/app.css">'
    b"</head><body></body></html>"
)


def fake_reader(files: dict[str, bytes], calls: list[str] | None = None):
    def read(_container: str, path: str) -> bytes:
        if calls is not None:
            calls.append(path)
        try:
            return files[path]
        except KeyError as exc:
            raise spa_verify.SpaVerificationError(f"cannot read {path}") from exc

    return read


def fake_fetch(files: dict[str, bytes]):
    def fetch(url: str) -> bytes:
        try:
            return files[url]
        except KeyError as exc:
            raise spa_verify.SpaVerificationError(f"cannot fetch {url}") from exc

    return fetch


def image_files() -> dict[str, bytes]:
    return {
        INDEX_PATH: INDEX,
        "/app/frontend/dist/assets/app.js": b"console.log('app')",
        "/app/frontend/dist/assets/app.css": b"body{color:red}",
    }


def served_files(index: bytes = INDEX) -> dict[str, bytes]:
    return {
        "http://127.0.0.1:37281/": index,
        "http://127.0.0.1:37281/assets/app.js": b"console.log('app')",
        "http://127.0.0.1:37281/assets/app.css": b"body{color:red}",
    }


def test_verifies_matching_index_and_assets() -> None:
    reports: list[str] = []
    verified = spa_verify.verify_served_spa(
        read_file=fake_reader(image_files()),
        fetch=fake_fetch(served_files()),
        report=reports.append,
    )
    assert verified == ["assets/app.js", "assets/app.css"]
    assert reports == [
        "verified app.js: 18 bytes",
        "verified app.css: 15 bytes",
    ]


def test_rejects_divergent_index_bytes() -> None:
    with pytest.raises(spa_verify.SpaVerificationError, match="served index"):
        spa_verify.verify_served_spa(
            read_file=fake_reader(image_files()),
            fetch=fake_fetch(served_files(index=INDEX + b"<!-- drift -->")),
        )


def test_rejects_divergent_asset_bytes_and_names_the_file() -> None:
    served = served_files()
    served["http://127.0.0.1:37281/assets/app.css"] = b"body{color:blue}"
    with pytest.raises(spa_verify.SpaVerificationError, match="app.css"):
        spa_verify.verify_served_spa(
            read_file=fake_reader(image_files()),
            fetch=fake_fetch(served),
        )


def test_rejects_missing_image_index() -> None:
    files = image_files()
    files.pop(INDEX_PATH)
    with pytest.raises(spa_verify.SpaVerificationError, match="index.html"):
        spa_verify.verify_served_spa(
            read_file=fake_reader(files),
            fetch=fake_fetch(served_files()),
        )


def test_rejects_index_without_asset_references() -> None:
    index = b"<html><body>no assets</body></html>"
    served = served_files(index=index)
    with pytest.raises(spa_verify.SpaVerificationError, match="no static asset"):
        spa_verify.verify_served_spa(
            read_file=fake_reader({**image_files(), INDEX_PATH: index}),
            fetch=fake_fetch(served),
        )


def test_rejects_path_traversal_without_reading_outside_dist() -> None:
    traversal = (
        b'<html><head><script src="/assets/../secrets.env"></script></head></html>'
    )
    calls: list[str] = []
    with pytest.raises(spa_verify.SpaVerificationError, match="unsafe asset path"):
        spa_verify.verify_served_spa(
            read_file=fake_reader({**image_files(), INDEX_PATH: traversal}, calls),
            fetch=fake_fetch(served_files(index=traversal)),
        )
    assert calls == [INDEX_PATH]


def test_ignores_non_assets_references_and_requires_captured_assets() -> None:
    # /static/* is outside the audited /assets/ contract; an index with only
    # such references is rejected as having no captured assets.
    index = b'<html><head><script src="/static/app.js"></script></head></html>'
    served = served_files(index=index)
    with pytest.raises(
        spa_verify.SpaVerificationError,
        match="no static asset references",
    ):
        spa_verify.verify_served_spa(
            read_file=fake_reader({**image_files(), INDEX_PATH: index}),
            fetch=fake_fetch(served),
        )


def test_image_read_failure_is_wrapped_with_path(monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise spa_verify.subprocess.CalledProcessError(1, ["docker", "exec"])

    monkeypatch.setattr(spa_verify.subprocess, "check_output", fail)
    with pytest.raises(spa_verify.SpaVerificationError, match="/app/frontend/dist/index.html"):
        spa_verify.read_image_file("kkmail-mail-core-app", INDEX_PATH)


def test_cli_returns_non_zero_when_verification_fails(monkeypatch) -> None:
    def fail(**_kwargs):
        raise spa_verify.SpaVerificationError("served index does not match")

    monkeypatch.setattr(spa_verify, "verify_served_spa", fail)
    assert spa_verify.main([]) == 1
