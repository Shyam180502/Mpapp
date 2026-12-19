from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker, scoped_session
from app.core.config import settings

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if "sqlite" in settings.database_url else {},
    echo=False
)

SessionLocal = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine))
Base = declarative_base()

def init_db():
    Base.metadata.create_all(bind=engine)
    if "sqlite" in settings.database_url:
        _migrate_sqlite_columns()


def _migrate_sqlite_columns():
    """Safely add newly introduced columns to existing SQLite tables."""
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(incidents)")).fetchall()}
        migrations = [
            ("assigned_to", "ALTER TABLE incidents ADD COLUMN assigned_to VARCHAR"),
            ("assigned_email", "ALTER TABLE incidents ADD COLUMN assigned_email VARCHAR"),
            ("resolution_notes", "ALTER TABLE incidents ADD COLUMN resolution_notes TEXT DEFAULT ''"),
        ]
        for col_name, ddl in migrations:
            if col_name not in cols:
                conn.execute(text(ddl))

