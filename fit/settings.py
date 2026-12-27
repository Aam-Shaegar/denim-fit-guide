import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from psycopg.conninfo import conninfo_to_dict


def environment():
    mode = os.getenv("TF_ENV", "production")
    if mode not in {"development", "staging", "production", "test"}:
        raise ValueError("environment")
    return mode


def isolated():
    return environment() in {"development", "test"}


def database_url():
    path = os.getenv("DATABASE_URL_FILE")
    dsn = Path(path).read_text().strip() if path else os.environ["DATABASE_URL"]
    if not dsn:
        raise ValueError("database configuration")
    info = conninfo_to_dict(dsn)
    if not isolated() and (
        info.get("sslmode") != "verify-full"
        or not info.get("host")
        or any(host.startswith(("/", "@")) for host in info["host"].split(","))
    ):
        raise ValueError("verified TLS required")
    return dsn


def checked_url(value: str):
    uri = urlsplit(value)
    if (
        not uri.hostname
        or uri.port == 0
        or uri.netloc.endswith(":")
        or any(c.isspace() or not c.isprintable() for c in value)
        or uri.username is not None
        or uri.password is not None
        or uri.query
        or uri.fragment
    ):
        raise ValueError("endpoint")
    if uri.scheme != "https" and not (
        isolated()
        and uri.scheme == "http"
        and uri.hostname in {"localhost", "127.0.0.1", "::1", "s3", "inference"}
    ):
        raise ValueError("verified TLS required")
    return value


def shop_name(value: str):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", value):
        raise ValueError("shop identifier")
    return value


def shop_list():
    return [shop_name(s.strip()) for s in os.environ["TF_SHOP_LIST"].split(",")]
