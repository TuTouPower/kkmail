from __future__ import annotations
import sys
from pathlib import Path
from logging.config import fileConfig

_SRC = Path(__file__).resolve().parents[3]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
from alembic import context
from sqlalchemy import engine_from_config, pool
from mail_core.db.base import Base
import mail_core.mail.storage

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)
target_metadata = Base.metadata
if not config.get_main_option("sqlalchemy.url"):
    from mail_core.db.session import database_url

    config.set_main_option("sqlalchemy.url", database_url().replace("%", "%%"))


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from mail_core.db.baseline import purge_legacy_app_settings

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
            purge_legacy_app_settings(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
