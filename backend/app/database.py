"""PostgreSQL session factory. Schema is managed by sql/001_schema.sql."""
import os
from collections.abc import Generator
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

_engine = None
_factory = None

# Hosts such as Neon and Render hand out postgres:// or postgresql:// URLs, which
# SQLAlchemy maps to psycopg2. This project installs psycopg 3, so name it explicitly.
_PLAIN_SCHEMES = ("postgresql://", "postgres://")

def database_url() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip()
    for scheme in _PLAIN_SCHEMES:
        if url.startswith(scheme):
            return "postgresql+psycopg://" + url[len(scheme):]
    if not url.startswith("postgresql+psycopg://"):
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection string")
    return url

def get_engine():
    global _engine, _factory
    if _engine is None:
        _engine = create_engine(database_url(), pool_pre_ping=True)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine

def get_db() -> Generator[Session, None, None]:
    get_engine()
    with _factory() as session:
        yield session


def transaction_time(db: Session):
    """Server receipt time for clocking evidence: the current transaction's start.

    This is the value PostgreSQL gives `now()` and therefore the `received_at`
    column default. Reading the clock in Python after waiting on row locks would
    stamp queued arrivals late and trip the receipt-tolerance validation flags.
    """
    return db.execute(text("SELECT now()")).scalar_one()
