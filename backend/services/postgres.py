"""Postgres dialect for the shared automation and outbound call stores."""

import os
from contextlib import contextmanager

from dotenv import dotenv_values

from config import BACKEND_DIR


def database_url():
    value = os.getenv('ORBIT_DATABASE_URL')
    if value is None:
        value = dotenv_values(BACKEND_DIR / '.env').get('ORBIT_DATABASE_URL')
    return (value or '').strip()


class Row(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def row_factory(cursor):
    names = [column.name for column in cursor.description or ()]
    return lambda values: Row(zip(names, values))


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, statement, values=()):
        if statement == 'BEGIN IMMEDIATE':
            # Legacy read/modify/write operations share a transaction lock.
            return self.connection.execute('SELECT pg_advisory_xact_lock(724061, 1)')
        if statement.startswith('PRAGMA table_info('):
            table = statement.removeprefix('PRAGMA table_info(').removesuffix(')')
            return self.connection.execute('SELECT column_name AS name FROM information_schema.columns '
                                           'WHERE table_schema=current_schema() AND table_name=%s', (table,))
        statement = statement.replace('CREATE VIEW IF NOT EXISTS', 'CREATE OR REPLACE VIEW')
        statement = statement.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'BIGSERIAL PRIMARY KEY')
        statement = statement.replace(' REAL ', ' DOUBLE PRECISION ')
        if 'INSERT OR IGNORE INTO' in statement:
            statement = statement.replace('INSERT OR IGNORE INTO', 'INSERT INTO') + ' ON CONFLICT DO NOTHING'
        statement = statement.replace('instr(lower(payload),lower(?))', 'strpos(lower(payload),lower(?))')
        return self.connection.execute(statement.replace('?', '%s'), values)

    def executescript(self, source):
        for statement in source.split(';'):
            if statement.strip():
                self.execute(statement.strip())


@contextmanager
def connect(dsn):
    try:
        import psycopg
    except ImportError as error:
        raise RuntimeError('Install the psycopg dependency before setting ORBIT_DATABASE_URL.') from error
    with psycopg.connect(dsn, row_factory=row_factory, connect_timeout=5) as connection:
        yield PostgresConnection(connection)
