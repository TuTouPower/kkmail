"""Application layer for user interface preference reads and updates."""

from __future__ import annotations

from dataclasses import dataclass

from mail_core.accounts.preferences import (
    UiPreferences,
    UiPreferencesPatch,
    get_preferences,
    update_preferences,
)
from mail_core.db.session import get_session_factory


@dataclass(frozen=True, slots=True)
class PreferencesDTO:
    preferences: UiPreferences
    initialized: bool


def get_preferences_app() -> PreferencesDTO:
    Session = get_session_factory()
    with Session() as session:
        preferences, initialized = get_preferences(session)
    return PreferencesDTO(preferences=preferences, initialized=initialized)


def update_preferences_app(
    patch: UiPreferencesPatch,
    *,
    only_if_uninitialized: bool = False,
) -> PreferencesDTO:
    Session = get_session_factory()
    with Session() as session:
        try:
            preferences, _ = update_preferences(
                session,
                patch,
                only_if_uninitialized=only_if_uninitialized,
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
    return PreferencesDTO(preferences=preferences, initialized=True)
