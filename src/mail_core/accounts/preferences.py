"""Persistent user interface preferences.

Preferences are stored as one versioned JSON document in ``app_settings`` so
partial updates can be merged atomically without mixing UI choices into the
public operational settings dictionary.
"""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from mail_core.mail.storage.models import AppSetting

log = logging.getLogger("mail_core.accounts.preferences")

PREFERENCES_SETTING_KEY = "ui_preferences_v1"
MAX_LIST_ITEMS = 1000
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class Shortcut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    ctrl: bool = False
    meta: bool = False
    shift: bool = False
    alt: bool = False


class SidebarSections(BaseModel):
    model_config = ConfigDict(extra="forbid")

    all_accounts: bool = True
    account_list: bool = True


class SidebarSectionsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    all_accounts: bool | None = None
    account_list: bool | None = None

    @model_validator(mode="after")
    def reject_explicit_null(self) -> "SidebarSectionsPatch":
        for name in self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError(f"{name} must not be null")
        return self


class UiPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hide_codes: bool = True
    theme: Literal["system", "light", "dark"] = "system"
    mail_body_dark_mode: Literal["smart", "original"] = "smart"
    account_icon_mode: Literal["none", "brand", "initials"] = "brand"
    ui_reference_enabled: bool = True
    ui_reference_shortcut: Shortcut | None = None
    sidebar_width: int = Field(default=260, ge=180, le=420)
    list_width: int = Field(default=360, ge=260, le=560)
    sidebar_collapsed: bool = False
    sort_newest: bool = True
    sidebar_sections: SidebarSections = Field(default_factory=SidebarSections)
    expanded_sidebar_groups: list[Identifier] = Field(
        default_factory=list, max_length=MAX_LIST_ITEMS
    )
    expanded_sidebar_categories: list[Identifier] = Field(
        default_factory=list, max_length=MAX_LIST_ITEMS
    )
    expanded_sidebar_accounts: list[Identifier] = Field(
        default_factory=list, max_length=MAX_LIST_ITEMS
    )


class UiPreferencesPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hide_codes: bool | None = None
    theme: Literal["system", "light", "dark"] | None = None
    mail_body_dark_mode: Literal["smart", "original"] | None = None
    account_icon_mode: Literal["none", "brand", "initials"] | None = None
    ui_reference_enabled: bool | None = None
    ui_reference_shortcut: Shortcut | None = None
    sidebar_width: int | None = Field(default=None, ge=180, le=420)
    list_width: int | None = Field(default=None, ge=260, le=560)
    sidebar_collapsed: bool | None = None
    sort_newest: bool | None = None
    sidebar_sections: SidebarSectionsPatch | None = None
    expanded_sidebar_groups: list[Identifier] | None = Field(
        default=None, max_length=MAX_LIST_ITEMS
    )
    expanded_sidebar_categories: list[Identifier] | None = Field(
        default=None, max_length=MAX_LIST_ITEMS
    )
    expanded_sidebar_accounts: list[Identifier] | None = Field(
        default=None, max_length=MAX_LIST_ITEMS
    )

    @model_validator(mode="after")
    def reject_explicit_null(self) -> "UiPreferencesPatch":
        nullable = {"ui_reference_shortcut"}
        for name in self.model_fields_set:
            if name not in nullable and getattr(self, name) is None:
                raise ValueError(f"{name} must not be null")
        return self


def _parse_preferences(value: str) -> UiPreferences:
    try:
        return UiPreferences.model_validate_json(value)
    except Exception:
        log.warning("stored UI preferences are invalid; falling back to defaults")
        return UiPreferences()


def get_preferences(session) -> tuple[UiPreferences, bool]:
    """Return the stored preferences and whether a stored document exists."""
    row = session.get(AppSetting, PREFERENCES_SETTING_KEY)
    if row is None:
        return UiPreferences(), False
    return _parse_preferences(row.value), True


def _merge_preferences(
    current: UiPreferences, patch: UiPreferencesPatch
) -> UiPreferences:
    changes = patch.model_dump(exclude_unset=True)
    sections = changes.pop("sidebar_sections", None)
    data = current.model_dump()
    data.update(changes)
    if sections is not None:
        data["sidebar_sections"] = {**data["sidebar_sections"], **sections}
    return UiPreferences.model_validate(data)


def update_preferences(
    session,
    patch: UiPreferencesPatch,
    *,
    only_if_uninitialized: bool = False,
) -> tuple[UiPreferences, bool]:
    """Atomically merge ``patch`` into the stored preference document.

    Returns ``(preferences, created_now)``. When ``only_if_uninitialized`` is
    true and a stored document already exists, the existing preferences are
    returned unchanged.
    """
    row = session.scalars(
        select(AppSetting)
        .where(AppSetting.key == PREFERENCES_SETTING_KEY)
        .with_for_update()
    ).one_or_none()
    created_now = False
    if row is None:
        default_json = UiPreferences().model_dump_json()
        inserted = session.execute(
            pg_insert(AppSetting)
            .values(key=PREFERENCES_SETTING_KEY, value=default_json)
            .on_conflict_do_nothing(index_elements=["key"])
            .returning(AppSetting.key)
        )
        created_now = inserted.scalar_one_or_none() is not None
        row = session.scalars(
            select(AppSetting)
            .where(AppSetting.key == PREFERENCES_SETTING_KEY)
            .with_for_update()
        ).one()

    if only_if_uninitialized and not created_now:
        return _parse_preferences(row.value), False

    current = UiPreferences() if created_now else _parse_preferences(row.value)
    updated = _merge_preferences(current, patch)
    row.value = updated.model_dump_json()
    session.flush()
    return updated, created_now
