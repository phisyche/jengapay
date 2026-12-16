"""Schema management. Fresh DB: run migrations. Pre-Alembic DB (built by create_all): add missing tables/columns, stamp head. Otherwise: upgrade head."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from .db import Base, engine, ensure_columns


def _cfg() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    return cfg


def run() -> str:
    tables = set(inspect(engine).get_table_names())
    cfg = _cfg()
    if "users" not in tables:
        command.upgrade(cfg, "head")
        return "migrated"
    if "alembic_version" not in tables:
        Base.metadata.create_all(engine)
        ensure_columns()
        command.stamp(cfg, "head")
        return "stamped"
    command.upgrade(cfg, "head")
    return "upgraded"
