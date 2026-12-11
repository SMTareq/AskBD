import psycopg

from app.core.config import get_settings


def connect() -> psycopg.Connection:
    """One short-lived connection as the read-only role."""
    return psycopg.connect(get_settings().database_url, autocommit=True)
