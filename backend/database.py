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
logger = logging.getLogger("saraathi.database")


# --------------------------------------------------
# LOAD ENVIRONMENT VARIABLES & SETUP ENGINE
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)

raw_db_url = os.getenv("DATABASE_URL", "").strip()


def _create_sqlite_engine(db_path: Path) -> Engine:
    """Create a SQLite engine with multi-threading support."""
    # Ensure parent directory exists
    db_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite_url = f"sqlite:///{db_path.as_posix()}"
    logger.info("Using SQLite database: %s", sqlite_url)
    return create_engine(
        sqlite_url,
        connect_args={"check_same_thread": False},
        echo=False,
    )


def initialize_engine() -> Engine:
    """
    Intelligently initializes the database engine:
    1. If PostgreSQL DATABASE_URL is configured, attempts connection.
    2. If PostgreSQL is unreachable or not configured, falls back to SQLite (saarthi.db).
    """
    default_sqlite_path = BASE_DIR / "saarthi.db"

    if raw_db_url and ("postgresql" in raw_db_url or "postgres" in raw_db_url):
        try:
            logger.info("Attempting connection to PostgreSQL...")
            pg_engine = create_engine(
                raw_db_url,
                pool_pre_ping=True,
                pool_recycle=1800,
                echo=False,
            )
            with pg_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info("PostgreSQL connection successful.")
            return pg_engine
        except Exception as e:
            logger.warning(
                "Could not connect to PostgreSQL (%s). Falling back to local SQLite at %s",
                e,
                default_sqlite_path,
            )
            return _create_sqlite_engine(default_sqlite_path)

    elif raw_db_url and raw_db_url.startswith("sqlite"):
        # Resolve relative SQLite path to absolute inside backend
        db_file_name = raw_db_url.replace("sqlite:///", "").replace("sqlite://", "")
        if db_file_name and not Path(db_file_name).is_absolute():
            resolved_path = BASE_DIR / db_file_name
        else:
            resolved_path = Path(db_file_name) if db_file_name else default_sqlite_path
        return _create_sqlite_engine(resolved_path)

    else:
        logger.info("DATABASE_URL not set or empty. Defaulting to local SQLite.")
        return _create_sqlite_engine(default_sqlite_path)


engine: Engine = initialize_engine()


# --------------------------------------------------
# AUTOMATIC SCHEMA INITIALIZATION
# --------------------------------------------------

def init_db() -> None:
    """Creates all required tables if they don't already exist."""
    is_sqlite = engine.dialect.name == "sqlite"
    id_type = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
    ts_type = "DATETIME DEFAULT CURRENT_TIMESTAMP" if is_sqlite else "TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP"
    date_type = "DATE DEFAULT CURRENT_DATE"

    try:
        with engine.begin() as conn:
            # 1. Users table
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS users (
                    id {id_type},
                    email VARCHAR(150) UNIQUE NOT NULL,
                    password_hash VARCHAR(256) NOT NULL,
                    phone VARCHAR(50),
                    role VARCHAR(30) DEFAULT 'guardian',
                    full_name VARCHAR(120) DEFAULT '',
                    receives_alerts INTEGER DEFAULT 1,
                    created_at {ts_type}
                );
            """))

            # Ensure new columns exist on pre-existing databases
            if is_sqlite:
                existing_cols = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()
                }
                if "role" not in existing_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(30) DEFAULT 'guardian'"))
                if "full_name" not in existing_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN full_name VARCHAR(120) DEFAULT ''"))
                if "receives_alerts" not in existing_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN receives_alerts INTEGER DEFAULT 1"))
            else:
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(30) DEFAULT 'guardian';"))
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name VARCHAR(120) DEFAULT '';"))
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS receives_alerts INTEGER DEFAULT 1;"))

            # 1b. Registered Alert Recipients (Guardian, Parent, Principal)
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS alert_recipients (
                    id {id_type},
                    name VARCHAR(120) DEFAULT '',
                    email VARCHAR(150) UNIQUE NOT NULL,
                    role VARCHAR(30) NOT NULL DEFAULT 'guardian',
                    phone VARCHAR(50) DEFAULT '',
                    active INTEGER DEFAULT 1,
                    created_at {ts_type}
                );
            """))

            # 2. Safety Events table
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS safety_events (
                    id {id_type},
                    event_type VARCHAR(50) NOT NULL,
                    camera_id VARCHAR(50) NOT NULL,
                    confidence REAL NOT NULL,
                    event_timestamp TIMESTAMP NOT NULL,
                    review_status VARCHAR(50) DEFAULT 'pending_review',
                    created_at {ts_type},
                    image_url TEXT
                );
            """))

            # 3. Child Attendance table
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS child_attendance (
                    id {id_type},
                    child_id VARCHAR(100) NOT NULL,
                    attendance_date {date_type},
                    check_in {ts_type},
                    camera_id VARCHAR(50),
                    UNIQUE (child_id, attendance_date)
                );
            """))
        logger.info("Database schema verified and up-to-date (%s dialect).", engine.dialect.name)
    except Exception as e:
        logger.error("Error during database schema initialization: %s", e)


# Run schema initialization on module load
init_db()


# --------------------------------------------------
# TEST DATABASE CONNECTION
# --------------------------------------------------

def test_connection() -> int:
    """Return 1 when the database connection works."""
    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        return result.scalar_one()


# --------------------------------------------------
# CHECK DATABASE STATUS
# --------------------------------------------------

def check_database() -> dict:
    """Check whether database is available."""
    try:
        result = test_connection()
        return {
            "status": "connected",
            "dialect": engine.dialect.name,
            "result": result,
        }
    except SQLAlchemyError as e:
        logger.exception("Database connection failed: %s", e)
        return {
            "status": "disconnected",
            "message": f"Unable to connect to database: {e}",
        }


# --------------------------------------------------
# CLOSE DATABASE CONNECTION POOL
# --------------------------------------------------

def close_database_connection() -> None:
    """Dispose of the SQLAlchemy connection pool."""
    engine.dispose()
