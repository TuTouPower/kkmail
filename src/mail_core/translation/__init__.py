"""Email body translation (t103)."""

from mail_core.translation.service import (
    TranslationError,
    TranslationInputError,
    TranslationNotConfigured,
    TranslationResult,
    TranslationService,
    TranslationServiceUnavailable,
    translation_config_from_settings,
)

__all__ = [
    "TranslationError",
    "TranslationInputError",
    "TranslationNotConfigured",
    "TranslationResult",
    "TranslationService",
    "TranslationServiceUnavailable",
    "translation_config_from_settings",
]
