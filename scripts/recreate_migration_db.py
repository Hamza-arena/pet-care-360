import os
import re
import sys
from urllib.parse import urlsplit, urlunsplit

import psycopg


IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def quote_identifier(value):
    if not IDENTIFIER.fullmatch(value):
        raise RuntimeError(f"Unsafe PostgreSQL database identifier: {value!r}")
    return '"' + value.replace('"', '""') + '"'


def connection_parts():
    source = os.environ.get("TEST_DATABASE_URL")
    if not source:
        raise RuntimeError("TEST_DATABASE_URL must be set.")
    parsed = urlsplit(source)
    database = parsed.path.lstrip("/")
    if not database or not IDENTIFIER.fullmatch(database):
        raise RuntimeError("TEST_DATABASE_URL must contain a simple database name for local recreation.")
    migration_name = os.environ.get("MIGRATION_DATABASE_NAME", f"{database}_migrations")
    if not IDENTIFIER.fullmatch(migration_name) or migration_name == database:
        raise RuntimeError("MIGRATION_DATABASE_NAME must be a different safe database name.")
    maintenance_url = urlunsplit(parsed._replace(path="/postgres"))
    migration_url = urlunsplit(parsed._replace(path=f"/{migration_name}"))
    return maintenance_url, database, migration_name, migration_url


def recreate():
    maintenance_url, _, migration_name, migration_url = connection_parts()
    with psycopg.connect(maintenance_url, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (migration_name,),
            )
            cursor.execute(f"DROP DATABASE IF EXISTS {quote_identifier(migration_name)}")
            cursor.execute(f"CREATE DATABASE {quote_identifier(migration_name)}")
    print(migration_url)


def drop():
    maintenance_url, _, migration_name, _ = connection_parts()
    with psycopg.connect(maintenance_url, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (migration_name,),
            )
            cursor.execute(f"DROP DATABASE IF EXISTS {quote_identifier(migration_name)}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"recreate", "drop"}:
        raise SystemExit("Usage: python scripts/recreate_migration_db.py recreate|drop")
    try:
        recreate() if sys.argv[1] == "recreate" else drop()
    except Exception as exc:
        raise SystemExit(str(exc)) from exc
