"""
Security/ops fix (TODO #2 в app/main.py): раньше схема БД создавалась только
через `Base.metadata.create_all()` при старте — без версионирования, без
возможности управляемо накатить/откатить конкретное изменение схемы в
production и без единого источника правды о том, что реально применено на
конкретной базе (schema drift risk из аудита, issue "Database & Model
Concerns").

Этот env.py использует ТОТ ЖЕ DATABASE_URL и тот же async-движок, что и само
приложение (app/core/config.py, app/core/database.py), чтобы миграции никогда
не могли случайно указать не на ту базу.
"""
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

# --- регистрируем ВСЕ модели на Base.metadata, иначе autogenerate их не увидит ---
from app.core.database import Base
from app.core.config import settings
from app.models import user as _user  # noqa: F401
from app.models import chat as _chat  # noqa: F401
from app.models import message as _message  # noqa: F401
from app.models import mls_key_package as _mls_key_package  # noqa: F401
from app.models import mls as _mls  # noqa: F401
from app.models import recovery as _recovery  # noqa: F401
from app.models import qr_login as _qr_login  # noqa: F401
from app.models import session as _session  # noqa: F401
from app.models import media as _media  # noqa: F401
from app.models import push as _push  # noqa: F401
from app.models import block as _block  # noqa: F401
from app.models import reaction as _reaction  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Подменяем sqlalchemy.url из alembic.ini на реальный DATABASE_URL приложения —
# один источник правды, а не два URL, которые могут разъехаться.
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)


def run_migrations_offline() -> None:
    url = settings.DATABASE_URL
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
