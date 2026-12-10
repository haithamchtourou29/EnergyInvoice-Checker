# File: backend/app/services/auth_service.py
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional

from app.models.user import Utilisateur
from app.core.security import hash_password, verify_password, create_access_token


async def register_user(db: AsyncSession, nom: str, email: str, password: str, role: str = "operateur") -> Utilisateur:
    """Create a new user in the DB."""
    existing = await db.execute(select(Utilisateur).where(Utilisateur.email == email))
    if existing.scalar_one_or_none():
        raise ValueError(f"Email already registered: {email}")

    user = Utilisateur(
        nom=nom,
        email=email,
        mot_de_passe=hash_password(password),
        role=role,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, email: str, password: str) -> Optional[Utilisateur]:
    """Return user if credentials are valid, else None."""
    result = await db.execute(select(Utilisateur).where(Utilisateur.email == email))
    user = result.scalar_one_or_none()
    if user and verify_password(password, user.mot_de_passe):
        return user
    return None


def generate_token(user: Utilisateur) -> str:
    return create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
