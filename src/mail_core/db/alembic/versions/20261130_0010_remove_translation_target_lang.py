"""t110: remove the ineffective translation target-language setting.

The target language is fixed to Simplified Chinese; the runtime field,
environment variable and public setting were removed. Delete any value left
behind by earlier versions so a stale row cannot resurface through settings
reads. Downgrade intentionally restores nothing: the old value had no effect.

Revises: 20261129_0009
"""

from __future__ import annotations

from alembic import op

revision = "20261130_0010"
down_revision = "20261129_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM app_settings WHERE key = 'translation_target_lang'")


def downgrade() -> None:
    """No-op: the removed setting never influenced translation output."""
