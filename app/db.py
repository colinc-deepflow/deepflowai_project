# app/db.py

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()


def _env_bool(name: str, default: str = "0") -> bool:
    value = (os.getenv(name, default) or "").strip().lower()
    return value in ("1", "true", "yes", "on")


def _db_url() -> str:
    host = os.environ["DB_HOST"]
    port = os.environ.get("DB_PORT", "3306")
    name = os.environ["DB_NAME"]
    user = os.environ["DB_USER"]
    password = os.environ["DB_PASSWORD"]

    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{name}?charset=utf8mb4"


def _connect_args() -> dict:
    ca_path = os.getenv("DB_SSL_CA")

    if not ca_path:
        return {}

    ssl_args: dict = {
        "ca": ca_path,
    }

    check_hostname = _env_bool("DB_SSL_CHECK_HOSTNAME", "1")

    if not check_hostname:
        ssl_args["check_hostname"] = False

    return {
        "ssl": ssl_args,
    }


engine = create_engine(
    _db_url(),
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args=_connect_args(),
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)

Base = declarative_base()


def get_db_engine():
    return engine
