import pytest

from app.database import database_url


@pytest.mark.parametrize("given", [
    "postgresql://u:p@host.neon.tech/db?sslmode=require",
    "postgres://u:p@host.neon.tech/db?sslmode=require",
    "postgresql+psycopg://u:p@host.neon.tech/db?sslmode=require",
    "  postgresql://u:p@host.neon.tech/db?sslmode=require\n",
])
def test_hosted_urls_use_psycopg3(monkeypatch, given):
    monkeypatch.setenv("DATABASE_URL", given)
    assert database_url() == "postgresql+psycopg://u:p@host.neon.tech/db?sslmode=require"


@pytest.mark.parametrize("given", ["", "sqlite:///x.db", "postgresql+psycopg2://u:p@h/db", "mysql://u:p@h/db"])
def test_rejects_other_urls(monkeypatch, given):
    monkeypatch.setenv("DATABASE_URL", given)
    with pytest.raises(RuntimeError):
        database_url()
