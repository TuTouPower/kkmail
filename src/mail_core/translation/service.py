"""Configurable email-body translation service (t103).

Only visible text segments are sent to an explicitly configured,
OpenAI-compatible chat-completions endpoint. Raw HTML, headers, attachments,
link targets and hidden content never leave the application. The credential is
resolved from a credential ref and is never stored in config or error text.
"""

from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from mail_core.config import MailCoreConfig, get_config
from mail_core.net.http_client import urlopen_outbound
from mail_core.net.policy import (
    NetworkSecurityError,
    OutboundSecurityPolicy,
    parse_allowed_cidrs,
    validate_http_url,
)
from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.translation_contract import (
    MAX_TRANSLATION_SEGMENTS,
    TARGET_LANG,
    control_characters_present,
    is_blank_segment,
    unicode_length,
)

MAX_SEGMENTS = MAX_TRANSLATION_SEGMENTS

_LITERAL_RE = re.compile(r"(https?://[^\s<>]+|www\.[^\s<>]+|\b\d{4,12}\b)")

_SYSTEM_PROMPT = (
    "You are an email body translation engine. Detect the source language automatically; "
    "do not ask the user for it. Translate every item to Simplified Chinese (zh-CN). "
    "Reply with a single JSON object of the form "
    '{"translations": ["...", "..."]} containing exactly the same number of items '
    "in exactly the same order as the input. Copy placeholder tokens such as {{KK0}}, "
    "URLs, numbers, verification codes and inline code verbatim. Do not translate "
    "subjects, addresses or metadata. Do not add commentary or explanations."
)


class TranslationError(Exception):
    """Base class for translation failures (safe to project to API errors)."""


class TranslationNotConfigured(TranslationError):
    """Translation is disabled or lacks endpoint / model / credentials."""


class TranslationEndpointError(TranslationError):
    """The configured endpoint fails static URL validation."""


class TranslationInputError(TranslationError):
    """Caller-supplied segments are invalid or exceed the configured budget."""


class TranslationServiceUnavailable(TranslationError):
    """The configured service failed, timed out or returned an invalid response."""


class TranslationTargetBlocked(TranslationServiceUnavailable):
    """The endpoint passed static validation but its resolved address was refused."""


@dataclass(frozen=True)
class TranslationResult:
    translations: tuple[str, ...]
    target_lang: str


def _protect_literals(texts: Sequence[str]) -> tuple[list[str], list[list[tuple[str, str]]]]:
    protected: list[str] = []
    per_text_literals: list[list[tuple[str, str]]] = []
    token_counter = 0
    for text in texts:
        literals: list[tuple[str, str]] = []

        def replace(match: re.Match[str]) -> str:
            nonlocal token_counter
            token = f"{{{{KK{token_counter}}}}}"
            token_counter += 1
            literals.append((token, match.group(0)))
            return token

        protected.append(_LITERAL_RE.sub(replace, text))
        per_text_literals.append(literals)
    return protected, per_text_literals


def _restore_literals(text: str, literals: Sequence[tuple[str, str]]) -> str:
    restored = text
    for token, literal in literals:
        if token in restored:
            restored = restored.replace(token, literal)
        else:
            restored = f"{restored} {literal}"
    return restored


def translation_config_from_settings(
    base: MailCoreConfig, overrides: Mapping[str, str]
) -> MailCoreConfig:
    """Overlay user-configured non-secret translation settings onto env config.

    Only keys already validated by settings_store are applied; the credential
    ref is a pointer name, never the secret value itself.
    """
    changes: dict[str, object] = {}
    if "translation_enabled" in overrides:
        changes["translation_enabled"] = overrides["translation_enabled"] == "1"
    for key in (
        "translation_endpoint",
        "translation_model",
    ):
        if key in overrides:
            changes[key] = overrides[key]
    if "translation_credential_ref" in overrides:
        changes["translation_api_key_ref"] = overrides["translation_credential_ref"]
    if "translation_max_chars" in overrides:
        changes["translation_max_chars"] = int(overrides["translation_max_chars"])
    if "translation_timeout_s" in overrides:
        changes["translation_timeout_s"] = float(overrides["translation_timeout_s"])
    return replace(base, **changes) if changes else base


class TranslationService:
    """Translate visible text segments through a configured OpenAI-compatible endpoint."""

    def __init__(
        self,
        config: MailCoreConfig | None = None,
        *,
        credential_store: CredentialStore | None = None,
    ) -> None:
        self._config = config or get_config()
        self._credential_store = credential_store
        self._validate_endpoint()

    def _validate_endpoint(self) -> None:
        endpoint = self._config.translation_endpoint.strip()
        if not endpoint:
            return
        policy = OutboundSecurityPolicy(
            allow_private_hosts=self._config.allow_private_hosts,
            allow_cidrs=parse_allowed_cidrs(self._config.proxy_allow_cidrs),
        )
        try:
            validate_http_url(endpoint, policy=policy)
        except NetworkSecurityError as exc:
            raise TranslationEndpointError(f"translation endpoint is invalid: {exc}") from exc

    @property
    def target_lang(self) -> str:
        return TARGET_LANG

    @property
    def max_segments(self) -> int:
        return MAX_SEGMENTS

    @property
    def max_chars(self) -> int:
        return self._config.translation_max_chars

    @property
    def timeout_s(self) -> float:
        return self._config.translation_timeout_s

    @property
    def configured(self) -> bool:
        config = self._config
        return bool(
            config.translation_enabled
            and config.translation_endpoint.strip()
            and config.translation_model.strip()
        )

    def _api_key(self) -> str:
        if not self.configured:
            raise TranslationNotConfigured("translation service is not configured")
        store = self._credential_store or get_credential_store()
        try:
            secret = store.get_secret(self._config.translation_api_key_ref)
        except (KeyError, ValueError, LookupError) as exc:
            raise TranslationNotConfigured("translation service credentials are not configured") from exc
        if not secret or not secret.strip():
            raise TranslationNotConfigured("translation service credentials are not configured")
        return secret

    def _validate(self, texts: Sequence[str]) -> None:
        if isinstance(texts, (str, bytes)) or not isinstance(texts, Sequence):
            raise TranslationInputError("translation segments must be an array of strings")
        if not texts:
            raise TranslationInputError("translation segments must not be empty")
        outbound = 0
        total = 0
        for text in texts:
            if not isinstance(text, str):
                raise TranslationInputError("translation segments must be an array of strings")
            if control_characters_present(text):
                raise TranslationInputError("translation segments contain unsupported control characters")
            if is_blank_segment(text):
                continue
            outbound += 1
            total += unicode_length(text)
        if outbound > MAX_SEGMENTS:
            raise TranslationInputError("too many translation segments")
        if total > self._config.translation_max_chars:
            raise TranslationInputError("translation content exceeds the configured limit")

    def translate(self, texts: Sequence[str]) -> TranslationResult:
        self._validate(texts)
        outbound_indexes = [index for index, text in enumerate(texts) if not is_blank_segment(text)]
        if not outbound_indexes:
            return TranslationResult(translations=tuple(texts), target_lang=TARGET_LANG)

        api_key = self._api_key()
        outbound_texts = [texts[index] for index in outbound_indexes]
        protected, per_text_literals = _protect_literals(outbound_texts)

        payload = {
            "model": self._config.translation_model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(protected, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        }
        req = urllib.request.Request(
            self._config.translation_endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )

        try:
            with urlopen_outbound(
                req,
                timeout=self._config.translation_timeout_s,
                security_policy=OutboundSecurityPolicy(
                    allow_private_hosts=self._config.allow_private_hosts,
                    allow_cidrs=parse_allowed_cidrs(self._config.proxy_allow_cidrs),
                ),
            ) as response:
                raw = response.read().decode("utf-8")
        except TranslationError:
            raise
        except NetworkSecurityError as exc:
            raise TranslationTargetBlocked("translation service target is not allowed") from None
        except (TimeoutError, socket.timeout):
            raise TranslationServiceUnavailable("translation service timed out") from None
        except (urllib.error.URLError, OSError):
            raise TranslationServiceUnavailable("translation service is unreachable") from None
        except Exception:
            raise TranslationServiceUnavailable("translation service request failed") from None

        try:
            envelope = json.loads(raw)
            content = envelope["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            translations = parsed["translations"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise TranslationServiceUnavailable("translation service returned an invalid response") from None

        if (
            not isinstance(translations, list)
            or len(translations) != len(protected)
            or any(not isinstance(item, str) for item in translations)
        ):
            raise TranslationServiceUnavailable("translation service returned an invalid response")

        translated = tuple(
            _restore_literals(item, literals)
            for item, literals in zip(translations, per_text_literals)
        )
        merged = list(texts)
        for index, translation in zip(outbound_indexes, translated):
            merged[index] = translation
        return TranslationResult(translations=tuple(merged), target_lang=TARGET_LANG)
