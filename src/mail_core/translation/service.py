from __future__ import annotations
import json
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urlencode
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
    GOOGLE_TRANSLATE_ENDPOINT,
    GOOGLE_TRANSLATE_MAX_CHARS,
    GOOGLE_TRANSLATE_MAX_SEGMENTS,
    GOOGLE_TRANSLATE_TIMEOUT_S,
    MAX_TRANSLATION_SEGMENTS,
    PRIVATE_TRANSLATION_ENDPOINT_USE_MESSAGE,
    TARGET_LANG,
    TRANSLATION_API_KEY_CREDENTIAL_REF,
    control_characters_present,
    is_blank_segment,
    normalize_translation_endpoint,
    parse_translation_provider,
    unicode_length,
)

MAX_SEGMENTS = MAX_TRANSLATION_SEGMENTS
_LITERAL_RE = re.compile("(https?://[^\\s<>]+|www\\.[^\\s<>]+|\\b\\d{4,12}\\b)")
_SYSTEM_PROMPT = 'You are an email body translation engine. Detect the source language automatically; do not ask the user for it. Translate every item to Simplified Chinese (zh-CN). Reply with a single JSON object of the form {"translations": ["...", "..."]} containing exactly the same number of items in exactly the same order as the input. Copy placeholder tokens such as {{KK0}}, URLs, numbers, verification codes and inline code verbatim. Do not translate subjects, addresses or metadata. Do not add commentary or explanations.'


class TranslationError(Exception):
    pass


class TranslationNotConfigured(TranslationError):
    pass


class TranslationEndpointError(TranslationError):
    pass


class TranslationPrivateEndpointError(TranslationEndpointError):
    pass


class TranslationInputError(TranslationError):
    pass


class TranslationServiceUnavailable(TranslationError):
    pass


class TranslationTargetBlocked(TranslationServiceUnavailable):
    pass


@dataclass(frozen=True)
class TranslationResult:
    translations: tuple[str, ...]
    target_lang: str


def _protect_literals(
    texts: Sequence[str],
) -> tuple[list[str], list[list[tuple[str, str]]]]:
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
    return (protected, per_text_literals)


def _restore_literals(text: str, literals: Sequence[tuple[str, str]]) -> str:
    restored = text
    for token, literal in literals:
        if token in restored:
            restored = restored.replace(token, literal)
        else:
            restored = f"{restored} {literal}"
    return restored


def _google_chunks(texts: Sequence[str]) -> list[list[str]]:
    chunks: list[list[str]] = []
    current: list[str] = []
    current_chars = 0
    for text in texts:
        length = unicode_length(text)
        if current and (
            len(current) >= GOOGLE_TRANSLATE_MAX_SEGMENTS
            or current_chars + length > GOOGLE_TRANSLATE_MAX_CHARS
        ):
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(text)
        current_chars += length
    if current:
        chunks.append(current)
    return chunks


def translation_config_from_settings(
    base: MailCoreConfig, overrides: Mapping[str, str]
) -> MailCoreConfig:
    changes: dict[str, object] = {}
    if "translation_enabled" in overrides:
        changes["translation_enabled"] = overrides["translation_enabled"] == "1"
    if "translation_provider" in overrides:
        provider = parse_translation_provider(overrides["translation_provider"])
        if provider is not None:
            changes["translation_provider"] = provider
    if "translation_allow_private_hosts" in overrides:
        changes["translation_allow_private_hosts"] = (
            overrides["translation_allow_private_hosts"] == "1"
        )
    for key in ("translation_endpoint", "translation_model"):
        if key in overrides:
            changes[key] = overrides[key]
    if "translation_max_chars" in overrides:
        changes["translation_max_chars"] = int(overrides["translation_max_chars"])
    if "translation_timeout_s" in overrides:
        changes["translation_timeout_s"] = float(overrides["translation_timeout_s"])
    return replace(base, **changes) if changes else base


class TranslationService:
    def __init__(
        self,
        config: MailCoreConfig | None = None,
        *,
        credential_store: CredentialStore | None = None,
    ) -> None:
        self._config = config or get_config()
        self._credential_store = credential_store
        self._effective_endpoint = self._validate_endpoint()

    def _outbound_policy(self) -> OutboundSecurityPolicy:
        return OutboundSecurityPolicy(
            allow_private_hosts=bool(
                self._config.allow_private_hosts
                or self._config.translation_allow_private_hosts
            ),
            allow_cidrs=parse_allowed_cidrs(self._config.proxy_allow_cidrs),
        )

    def _validate_endpoint(self) -> str:
        if self._config.translation_provider == "google":
            return GOOGLE_TRANSLATE_ENDPOINT
        endpoint = self._config.translation_endpoint.strip()
        if not endpoint:
            return ""
        try:
            normalized = normalize_translation_endpoint(endpoint)
        except (NetworkSecurityError, ValueError) as exc:
            raise TranslationEndpointError(
                f"translation endpoint is invalid: {exc}"
            ) from exc
        try:
            validate_http_url(normalized, policy=self._outbound_policy())
        except NetworkSecurityError as exc:
            raise TranslationPrivateEndpointError(
                PRIVATE_TRANSLATION_ENDPOINT_USE_MESSAGE
            ) from exc
        return normalized

    @property
    def provider(self) -> str:
        return self._config.translation_provider

    @property
    def target_lang(self) -> str:
        return TARGET_LANG

    @property
    def max_segments(self) -> int:
        return (
            GOOGLE_TRANSLATE_MAX_SEGMENTS if self.provider == "google" else MAX_SEGMENTS
        )

    @property
    def max_chars(self) -> int:
        return (
            GOOGLE_TRANSLATE_MAX_CHARS
            if self.provider == "google"
            else self._config.translation_max_chars
        )

    @property
    def timeout_s(self) -> float:
        return (
            GOOGLE_TRANSLATE_TIMEOUT_S
            if self.provider == "google"
            else self._config.translation_timeout_s
        )

    @property
    def configured(self) -> bool:
        config = self._config
        if config.translation_provider == "google":
            return bool(config.translation_enabled)
        return bool(
            config.translation_enabled
            and self._effective_endpoint
            and config.translation_model.strip()
        )

    def _api_key(self) -> str:
        if not self.configured:
            raise TranslationNotConfigured("translation service is not configured")
        store = self._credential_store or get_credential_store()
        try:
            secret = store.get_secret(TRANSLATION_API_KEY_CREDENTIAL_REF)
        except (KeyError, ValueError, LookupError) as exc:
            raise TranslationNotConfigured(
                "翻译服务未配置 API 密钥，请在「设置 → 通用 → 翻译服务」中输入密钥并保存。"
            ) from exc
        if not secret or not secret.strip():
            raise TranslationNotConfigured(
                "翻译服务未配置 API 密钥，请在「设置 → 通用 → 翻译服务」中输入密钥并保存。"
            )
        return secret

    def _validate(self, texts: Sequence[str]) -> None:
        if isinstance(texts, (str, bytes)) or not isinstance(texts, Sequence):
            raise TranslationInputError(
                "translation segments must be an array of strings"
            )
        if not texts:
            raise TranslationInputError("translation segments must not be empty")
        outbound = 0
        total = 0
        for text in texts:
            if not isinstance(text, str):
                raise TranslationInputError(
                    "translation segments must be an array of strings"
                )
            if control_characters_present(text):
                raise TranslationInputError(
                    "translation segments contain unsupported control characters"
                )
            if is_blank_segment(text):
                continue
            outbound += 1
            total += unicode_length(text)
        if outbound > self.max_segments:
            raise TranslationInputError("too many translation segments")
        if total > self.max_chars:
            raise TranslationInputError(
                "translation content exceeds the configured limit"
            )

    def translate(self, texts: Sequence[str]) -> TranslationResult:
        self._validate(texts)
        outbound_indexes = [
            index for index, text in enumerate(texts) if not is_blank_segment(text)
        ]
        if not outbound_indexes:
            return TranslationResult(translations=tuple(texts), target_lang=TARGET_LANG)
        if self.provider == "google":
            return self._translate_google(texts, outbound_indexes)
        return self._translate_openai(texts, outbound_indexes)

    def _read_response(self, req: urllib.request.Request, *, timeout: float) -> str:
        try:
            with urlopen_outbound(
                req, timeout=timeout, security_policy=self._outbound_policy()
            ) as response:
                return response.read().decode("utf-8")
        except TranslationError:
            raise
        except NetworkSecurityError:
            raise TranslationTargetBlocked(
                PRIVATE_TRANSLATION_ENDPOINT_USE_MESSAGE
            ) from None
        except (TimeoutError, socket.timeout):
            raise TranslationServiceUnavailable(
                "translation service timed out"
            ) from None
        except (urllib.error.URLError, OSError):
            raise TranslationServiceUnavailable(
                "translation service is unreachable"
            ) from None
        except Exception:
            raise TranslationServiceUnavailable(
                "translation service request failed"
            ) from None

    def _translate_openai(
        self, texts: Sequence[str], outbound_indexes: Sequence[int]
    ) -> TranslationResult:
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
            self._effective_endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        raw = self._read_response(req, timeout=self.timeout_s)
        try:
            envelope = json.loads(raw)
            content = envelope["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            translations = parsed["translations"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise TranslationServiceUnavailable(
                "translation service returned an invalid response"
            ) from None
        if (
            not isinstance(translations, list)
            or len(translations) != len(protected)
            or any((not isinstance(item, str) for item in translations))
        ):
            raise TranslationServiceUnavailable(
                "translation service returned an invalid response"
            )
        translated = tuple(
            (
                _restore_literals(item, literals)
                for item, literals in zip(translations, per_text_literals)
            )
        )
        merged = list(texts)
        for index, translation in zip(outbound_indexes, translated):
            merged[index] = translation
        return TranslationResult(translations=tuple(merged), target_lang=TARGET_LANG)

    def _translate_google(
        self, texts: Sequence[str], outbound_indexes: Sequence[int]
    ) -> TranslationResult:
        if not self.configured:
            raise TranslationNotConfigured("translation service is not configured")
        outbound_texts = [texts[index] for index in outbound_indexes]
        protected, per_text_literals = _protect_literals(outbound_texts)
        translations: list[str] = []
        for chunk in _google_chunks(protected):
            form = urlencode(
                [("client", "gtx"), ("sl", "auto"), ("tl", TARGET_LANG)]
                + [("q", text) for text in chunk]
            )
            req = urllib.request.Request(
                f"{GOOGLE_TRANSLATE_ENDPOINT}?client=gtx&sl=auto&tl={TARGET_LANG}",
                data=form.encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            raw = self._read_response(req, timeout=self.timeout_s)
            try:
                parsed = json.loads(raw)
            except ValueError:
                raise TranslationServiceUnavailable(
                    "translation service returned an invalid response"
                ) from None
            if not isinstance(parsed, list) or len(parsed) != len(chunk):
                raise TranslationServiceUnavailable(
                    "translation service returned an invalid response"
                )
            for item in parsed:
                if isinstance(item, list) and item and isinstance(item[0], str):
                    translations.append(item[0])
                elif isinstance(item, str):
                    translations.append(item)
                else:
                    raise TranslationServiceUnavailable(
                        "translation service returned an invalid response"
                    )
        translated = tuple(
            (
                _restore_literals(item, literals)
                for item, literals in zip(translations, per_text_literals)
            )
        )
        merged = list(texts)
        for index, translation in zip(outbound_indexes, translated):
            merged[index] = translation
        return TranslationResult(translations=tuple(merged), target_lang=TARGET_LANG)
