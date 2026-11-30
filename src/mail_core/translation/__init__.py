"""Email body translation (t103)."""

from mail_core.translation.service import (
    TranslationEndpointError,
    TranslationError,
    TranslationInputError,
    TranslationNotConfigured,
    TranslationResult,
    TranslationService,
    TranslationServiceUnavailable,
    TranslationTargetBlocked,
    translation_config_from_settings,
)

__all__ = [
    "TranslationEndpointError",
    "TranslationError",
    "TranslationInputError",
    "TranslationNotConfigured",
    "TranslationResult",
    "TranslationService",
    "TranslationServiceUnavailable",
    "TranslationTargetBlocked",
    "translation_config_from_settings",
]
