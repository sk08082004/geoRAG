from sqlalchemy import create_engine 
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from app.environment import get_database_url

DATABASE_URL = get_database_url()

if not DATABASE_URL:
    raise ValueError(
        "DATABASE_URL is missing. Set it in the process environment or "
        "selected backend environment file."
    )

# Create the database engine
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
)

# Base class for all database models
class Base(DeclarativeBase):
    pass


# Create a reusable database session factory
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


# Dependency for FastAPI database routes
def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
