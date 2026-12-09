import os
from pathlib import Path

import pytest
from modama_formats import cli as formats_cli
from modama_search import indexer
from pytest_postgresql import factories

# The server of the PostgreSQL package (Debian: postgresql-17), started once per run
PG_CTL = next(Path("/usr/lib/postgresql").glob("*/bin/pg_ctl"), None)
postgresql_proc = factories.postgresql_proc(
    executable=str(PG_CTL) if PG_CTL else "pg_ctl"
)
postgresql = factories.postgresql("postgresql_proc")


@pytest.fixture
def conn(postgresql):
    indexer.create(postgresql)
    return postgresql


@pytest.fixture(scope="session")
def formats():
    """Every installed format collection enabled, with the MIME database built, as the command does."""
    import argparse

    _, enabled, _ = formats_cli.configure(
        argparse.Namespace(config=None, select=None, ignore=None)
    )
    return enabled


@pytest.fixture(scope="session")
def sample(tmp_path_factory) -> Path:
    from modama_formats_common import sampletree

    root = tmp_path_factory.mktemp("sample") / "tree"
    assert sampletree.main([str(root)]) == 0
    return root


def dsn_of(conn) -> str:
    info = conn.info
    return (
        f"host={info.host} port={info.port} user={info.user} dbname={info.dbname}"
        + (f" password={info.password}" if info.password else "")
    )


@pytest.fixture
def env(conn):
    return {**os.environ, "MODAMA_SEARCH_DB": dsn_of(conn)}
