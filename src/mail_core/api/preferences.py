"""Authenticated user-interface preferences API."""

from __future__ import annotations

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field

from mail_core.accounts.preferences import UiPreferences, UiPreferencesPatch
from mail_core.mail.application.preferences import (
    PreferencesDTO,
    get_preferences_app,
    update_preferences_app,
)

router = APIRouter(prefix="/api/preferences", tags=["preferences"])


class PreferencesOut(BaseModel):
    preferences: UiPreferences
    initialized: bool


class PreferencesUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferences: UiPreferencesPatch = Field(default_factory=UiPreferencesPatch)
    only_if_uninitialized: bool = False


def _out(result: PreferencesDTO) -> PreferencesOut:
    return PreferencesOut(
        preferences=result.preferences,
        initialized=result.initialized,
    )


@router.get("", response_model=PreferencesOut)
def get_preferences(response: Response) -> PreferencesOut:
    response.headers["Cache-Control"] = "no-store"
    return _out(get_preferences_app())


@router.patch("", response_model=PreferencesOut)
def patch_preferences(body: PreferencesUpdateIn) -> PreferencesOut:
    return _out(
        update_preferences_app(
            body.preferences,
            only_if_uninitialized=body.only_if_uninitialized,
        )
    )
