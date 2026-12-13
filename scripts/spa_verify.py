"""Served SPA byte verification for ``scripts/deploy_embedded.sh`` (t0247).

The deploy script used to carry this logic as an inline heredoc, which could
only be exercised by faking the whole Python step. The comparison now lives
here so unit tests can drive the real branches without Docker or a live app.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import PurePosixPath
from typing import Callable
from urllib.request import urlopen

CONTAINER = "kkmail-mail-core-app"
BASE_URL = "http://127.0.0.1:37281"
IMAGE_DIST = "/app/frontend/dist"
ASSET_RE = re.compile(rb'(?:src|href)="(/assets/[^\"]+)"')


class SpaVerificationError(RuntimeError):
    """Raised when served SPA bytes do not match the deployed image."""


def read_image_file(container: str, path: str) -> bytes:
    try:
        return subprocess.check_output(["docker", "exec", container, "cat", path])
    except subprocess.CalledProcessError as exc:
        raise SpaVerificationError(f"cannot read {path} from {container}") from exc


def fetch_served(url: str, timeout: int = 10) -> bytes:
    with urlopen(url, timeout=timeout) as response:
        return response.read()


def _asset_relative_path(raw_path: bytes) -> PurePosixPath:
    # ASSET_RE only captures /assets/ references; the remaining guard rejects
    # traversal such as /assets/../secrets.env before any image read happens.
    relative = PurePosixPath(raw_path.decode("utf-8").lstrip("/"))
    if ".." in relative.parts:
        raise SpaVerificationError(
            f"unsafe asset path in served index: {raw_path.decode('utf-8')}"
        )
    return relative


def verify_served_spa(
    *,
    container: str = CONTAINER,
    base_url: str = BASE_URL,
    read_file: Callable[[str, str], bytes] = read_image_file,
    fetch: Callable[[str], bytes] = fetch_served,
    report: Callable[[str], None] | None = None,
) -> list[str]:
    """Verify served index/assets byte-for-byte against the deployed image.

    Returns the verified asset paths. Raises ``SpaVerificationError`` when the
    index, any asset, or an asset reference is missing, unsafe, or divergent.
    """
    image_index = read_file(container, f"{IMAGE_DIST}/index.html")
    served_index = fetch(f"{base_url}/")
    if image_index != served_index:
        raise SpaVerificationError("served index does not match the deployed image")

    raw_assets = ASSET_RE.findall(served_index)
    if not raw_assets:
        raise SpaVerificationError("served index has no static asset references")

    verified: list[str] = []
    for raw_path in raw_assets:
        relative = _asset_relative_path(raw_path)
        asset_path = raw_path.decode("utf-8")
        image_asset = read_file(container, f"{IMAGE_DIST}/{relative.as_posix()}")
        served_asset = fetch(f"{base_url}{asset_path}")
        if image_asset != served_asset:
            raise SpaVerificationError(f"served asset differs from image: {relative.name}")
        if report is not None:
            report(f"verified {relative.name}: {len(served_asset)} bytes")
        verified.append(relative.as_posix())
    return verified


def main(argv: list[str] | None = None) -> int:
    del argv
    try:
        verify_served_spa(report=print)
    except SpaVerificationError as exc:
        print(f"SPA verification failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
