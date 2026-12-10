# File: backend/app/core/database.py
# Connexion à Neon PostgreSQL via SQLAlchemy (async)

import os
from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

load_dotenv()

# Lire l'URL depuis les variables d'environnement (.env)
# Format Neon : postgresql+asyncpg://user:password@ep-xxx.region.aws.neon.tech/dbname?sslmode=require
DATABASE_URL = os.getenv("DATABASE_URL", "")

if not DATABASE_URL:
    raise ValueError(
        "DATABASE_URL n'est pas définie dans .env.\n"
        "Format attendu: postgresql+asyncpg://user:password@ep-xxx.region.aws.neon.tech/dbname?sslmode=require"
    )

# Remplacer le préfixe si l'URL vient de Neon sans le driver asyncpg
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

engine = create_async_engine(
    DATABASE_URL,
    echo=False,         # Mettre True pour voir les requêtes SQL dans les logs
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True, # Teste la connexion avant chaque requête (évite ConnectionDoesNotExistError)
    pool_recycle=120,   # Recycle les connexions toutes les 2 minutes (évite timeout Neon serverless)
    connect_args={"ssl": "require"},
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db():
    """Dépendance FastAPI : fournit une session DB et la ferme après usage."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            if session.is_active:
                await session.commit()
        except Exception:
            try:
                if session.is_active:
                    await session.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                await session.close()
            except Exception:
                pass
