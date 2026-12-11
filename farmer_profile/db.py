"""The migration's connections to the databases: named, and with a lock timeout.

Each connection carries the name of the program that opened it (application_name:
farmer-profile-migrate, -history, -health, -verify), so that pg_stat_activity shows
who waits for whom. A row or table lock that someone else holds for longer than
MIGRATION_LOCK_TIMEOUT ends the statement with an error instead of waiting for ever:
migrate.py tries the batch again (MIGRATION_RETRY_DELAYS), then stops and says why.
0 waits for ever, as PostgreSQL does by default (issue 71).

The setting is made with set_config once connected, not with the "options" startup
parameter, which PgBouncer refuses.
"""
import os
import pathlib
import sys

import psycopg2
from sqlalchemy import create_engine, event

LOCK_TIMEOUT = os.environ.get("MIGRATION_LOCK_TIMEOUT", "30s")


def application_name() -> str:
    program = pathlib.Path(sys.argv[0]).stem if sys.argv and sys.argv[0] else ""
    return f"farmer-profile-{program}"[:63] if program else "farmer-profile"


def _set_up(conn):
    was = conn.autocommit
    conn.autocommit = True  # a setting made in a transaction would go with its rollback
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('lock_timeout', %s, false)", (LOCK_TIMEOUT,))
    finally:
        conn.autocommit = was


def engine(dsn, **kw):
    """create_engine, each of whose connections is named and has the lock timeout."""
    out = create_engine(dsn, connect_args={"application_name": application_name()}, **kw)
    event.listen(out, "connect", lambda conn, _record: _set_up(conn))
    return out


def connect(dsn):
    """psycopg2.connect, named and with the lock timeout. Takes a SQLAlchemy URL too."""
    for prefix in ("postgresql+psycopg2://", "postgresql+psycopg://"):
        if dsn.startswith(prefix):
            dsn = "postgresql://" + dsn[len(prefix):]
    conn = psycopg2.connect(dsn, application_name=application_name())
    _set_up(conn)
    return conn
