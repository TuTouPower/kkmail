"""AccountAlias persistence: atomic upsert, clean listing, normalized delete."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from mail_core.mail.domain.recipient_aliases import normalize_addr_spec
from mail_core.mail.storage.models import Account, AccountAlias


@dataclass(frozen=True, slots=True)
class AliasUpsertResult:
    cleaned: list[str]
    inserted: list[str]


def _primary_email(session: Session, account_id: uuid.UUID) -> str | None:
    account = session.get(Account, account_id)
    if account is None:
        return None
    return normalize_addr_spec(account.email)


def clean_alias_list(raw_values: Iterable[object], primary_email: str | None) -> list[str]:
    primary = normalize_addr_spec(primary_email) if primary_email else None
    out: set[str] = set()
    for value in raw_values:
        cleaned = normalize_addr_spec(value)  # type: ignore[arg-type]
        if cleaned is not None and cleaned != primary:
            out.add(cleaned)
    return sorted(out)


def list_account_aliases(session: Session, account_id: uuid.UUID) -> list[str]:
    rows = session.scalars(
        select(AccountAlias.alias_email).where(AccountAlias.account_id == account_id)
    ).all()
    return clean_alias_list(rows, _primary_email(session, account_id))


def upsert_account_aliases(
    session: Session,
    *,
    account_id: uuid.UUID,
    aliases: Iterable[object],
    source: str,
) -> AliasUpsertResult:
    """Atomically upsert aliases via PostgreSQL ON CONFLICT; source is preserved on conflict."""
    cleaned = clean_alias_list(aliases, _primary_email(session, account_id))
    if not cleaned:
        return AliasUpsertResult(cleaned=[], inserted=[])
    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(AccountAlias)
        .values(
            [
                {
                    "id": uuid.uuid4(),
                    "account_id": account_id,
                    "alias_email": alias,
                    "source": source,
                    "first_seen_at": now,
                    "last_seen_at": now,
                }
                for alias in cleaned
            ]
        )
        .on_conflict_do_update(
            constraint="uq_account_aliases_account_email",
            set_={"last_seen_at": now},
        )
        .returning(
            AccountAlias.alias_email,
            literal_column("(xmax = 0)").label("inserted"),
        )
    )
    rows = session.execute(stmt).all()
    inserted = sorted(str(alias) for alias, was_inserted in rows if was_inserted)
    session.flush()
    return AliasUpsertResult(cleaned=cleaned, inserted=inserted)


def delete_account_alias(
    session: Session, *, account_id: uuid.UUID, alias: object
) -> bool:
    """Directly delete all rows matching the normalized alias (including legacy un-normalized rows)."""
    cleaned = normalize_addr_spec(alias)  # type: ignore[arg-type]
    if cleaned is None:
        return False
    rows = session.scalars(
        select(AccountAlias).where(AccountAlias.account_id == account_id)
    ).all()
    matched = [row for row in rows if normalize_addr_spec(row.alias_email) == cleaned]
    for row in matched:
        session.delete(row)
    if matched:
        session.flush()
    return bool(matched)
