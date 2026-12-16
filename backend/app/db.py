from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


@lru_cache(maxsize=1)
def get_app_engine() -> Engine:
    settings = get_settings()
    return create_engine(settings.app_db_url, pool_pre_ping=True, pool_size=10)


@lru_cache(maxsize=1)
def get_sandbox_admin_engine() -> Engine:
    settings = get_settings()
    return create_engine(settings.sandbox_admin_db_url, pool_pre_ping=True, pool_size=5)


@lru_cache(maxsize=1)
def get_sandbox_ro_engine() -> Engine:
    settings = get_settings()
    return create_engine(settings.sandbox_ro_db_url, pool_pre_ping=True, pool_size=10)


@lru_cache(maxsize=1)
def get_sandbox_ddl_engine() -> Engine:
    settings = get_settings()
    return create_engine(settings.sandbox_ddl_db_url, pool_pre_ping=True, pool_size=5)


def get_app_session() -> Session:
    factory = sessionmaker(bind=get_app_engine(), expire_on_commit=False)
    return factory()


def reset_engines() -> None:
    for fn in (
        get_app_engine,
        get_sandbox_admin_engine,
        get_sandbox_ro_engine,
        get_sandbox_ddl_engine,
    ):
        fn.cache_clear()
