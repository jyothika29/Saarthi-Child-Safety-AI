
import os
import logging
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError


# --------------------------------------------------
# LOGGING
# --------------------------------------------------

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# --------------------------------------------------
# LOAD ENVIRONMENT VARIABLES
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)

DATABASE_URL = os.getenv("DATABASE_URL")


# --------------------------------------------------
# CREATE DATABASE ENGINE
# --------------------------------------------------

if not DATABASE_URL:
    raise RuntimeError(
        f"DATABASE_URL not found. Check your .env file: {ENV_FILE}"
    )

engine: Engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
    echo=False,
)


# --------------------------------------------------
# TEST DATABASE CONNECTION
# --------------------------------------------------

def test_connection() -> int:
    """Return 1 when the PostgreSQL connection works."""
    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        return result.scalar_one()


# --------------------------------------------------
# CHECK DATABASE STATUS
# --------------------------------------------------

def check_database() -> dict:
    """Check whether PostgreSQL is available."""
    try:
        result = test_connection()

        return {
            "status": "connected",
            "result": result,
        }

    except SQLAlchemyError:
        logger.exception("PostgreSQL connection failed.")

        return {
            "status": "disconnected",
            "message": "Unable to connect to PostgreSQL.",
        }


# --------------------------------------------------
# CLOSE DATABASE CONNECTION POOL
# --------------------------------------------------

def close_database_connection() -> None:
    """Dispose of the SQLAlchemy connection pool."""
    engine.dispose()
