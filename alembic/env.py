import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import get_settings
from app.db import Base

# Importing the modules package registers every module's SQLAlchemy models
# against Base.metadata so autogenerate sees them.
import app.modules  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
db_url = (
    settings.database_url_test
    if os.environ.get("V2DTEX_USE_TEST_DB") == "1"
    else settings.database_url
)
config.set_main_option("sqlalchemy.url", db_url)

target_metadata = Base.metadata

V2D_SCHEMAS = [
    "core",
    "audit",
    "integration",
    "partner",
    "master",
    "sales",
    "purchase",
    "inventory",
    "production",
    "planning",
    "quality",
    "costing",
    "finance",
    "hr",
    "maintenance",
    "mes",
    "portal",
    "workflow",
    "analytics",
    "ai",
    "cutting",
    # V2D-CHM — Specialty Chemicals edition (Goulston).
    "formulation",
    "batch",
    "qa_release",
    "regulatory",
    "cts",
    "lab",
    "chem_ai",
]


def include_object(object, name, type_, reflected, compare_to):
    if type_ == "table" and getattr(object, "schema", None) in (None, "public"):
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        for schema in V2D_SCHEMAS:
            connection.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            include_object=include_object,
            version_table_schema="public",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
