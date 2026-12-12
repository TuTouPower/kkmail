from __future__ import annotations
import math
import re
from urllib.parse import urlunsplit
from mail_core.net.policy import validate_http_url

TARGET_LANG = "zh-CN"
MAX_TRANSLATION_SEGMENTS = 500
MIN_TRANSLATION_MAX_CHARS = 1
MAX_TRANSLATION_MAX_CHARS = 2000000
MIN_TRANSLATION_TIMEOUT_S = 1.0
MAX_TRANSLATION_TIMEOUT_S = 600.0
_CONTROL_RE = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f]")
TRANSLATION_API_KEY_CREDENTIAL_REF = "setting:translation_api_key"
TRANSLATION_PROVIDERS = frozenset({"openai", "google"})
GOOGLE_TRANSLATE_ENDPOINT = "https://translate.googleapis.com/translate_a/t"
GOOGLE_TRANSLATE_MAX_SEGMENTS = 100
GOOGLE_TRANSLATE_MAX_CHARS = 4500
GOOGLE_TRANSLATE_TIMEOUT_S = 20.0
UNRECOGNIZED_TRANSLATION_ENDPOINT_PATH_MESSAGE = "翻译服务端点路径无效：请填写服务根地址、/v1 地址或以 /chat/completions 结尾的完整地址（不含 # 片段）。"
PRIVATE_TRANSLATION_ENDPOINT_WRITE_MESSAGE = "翻译服务端点指向私有或回环地址，默认已拦截；如需连接本地或内网翻译服务，请先在翻译服务设置中开启「允许私有/回环端点」后再保存，否则请关闭该开关并使用公网端点。"
PRIVATE_TRANSLATION_ENDPOINT_USE_MESSAGE = "翻译服务端点指向私有或回环地址，当前已被阻止；如需使用请在「设置 → 通用 → 翻译服务」中开启「允许私有/回环端点」，否则请保持关闭并更换为公网端点。"


def unicode_length(text: str) -> int:
    return len(text)


def is_blank_segment(text: str) -> bool:
    return not text.strip()


def control_characters_present(text: str) -> bool:
    return _CONTROL_RE.search(text) is not None


def parse_translation_max_chars(value: object) -> int | None:
    try:
        chars = int(value)
    except (TypeError, ValueError):
        return None
    if chars < MIN_TRANSLATION_MAX_CHARS or chars > MAX_TRANSLATION_MAX_CHARS:
        return None
    return chars


def parse_translation_provider(value: object) -> str | None:
    provider = str(value or "").strip()
    return provider if provider in TRANSLATION_PROVIDERS else None


def parse_translation_timeout_s(value: object) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if (
        not math.isfinite(seconds)
        or seconds < MIN_TRANSLATION_TIMEOUT_S
        or seconds > MAX_TRANSLATION_TIMEOUT_S
    ):
        return None
    return seconds


def normalize_translation_endpoint(raw_url: str) -> str:
    trimmed = str(raw_url or "").strip()
    if not trimmed:
        return ""
    parts = validate_http_url(trimmed, reject_private_syntax=False)
    if parts.fragment:
        raise ValueError(UNRECOGNIZED_TRANSLATION_ENDPOINT_PATH_MESSAGE)
    path = parts.path or ""
    if path in ("", "/"):
        normalized_path = "/v1/chat/completions"
    elif (path == "/v1" or path.endswith("/v1")) and not path.endswith("//v1"):
        normalized_path = f"{path}/chat/completions"
    elif (path == "/v1/" or path.endswith("/v1/")) and not path.endswith("//v1/"):
        normalized_path = f"{path[:-1]}/chat/completions"
    elif path.endswith("/chat/completions") and not path.endswith("//chat/completions"):
        normalized_path = path
    else:
        raise ValueError(UNRECOGNIZED_TRANSLATION_ENDPOINT_PATH_MESSAGE)
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc, normalized_path, parts.query, "")
    )
