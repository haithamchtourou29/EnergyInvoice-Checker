from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_access_token
from app.services.auth_service import authenticate_user, register_user, generate_token
from app.models.user import Utilisateur
from sqlalchemy import select

router = APIRouter(prefix="/auth", tags=["Authentification"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


# ── Schemas Pydantic ──────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    nom: str
    email: str
    password: str
    role: str = "operateur"


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    nom: str
    role: str


class UserOut(BaseModel):
    id: int
    nom: str
    email: str
    role: str

    class Config:
        from_attributes = True


# ── Dependency: get current user ──────────────────────────────────────────────

async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> Optional[Utilisateur]:
    if not token:
        return None
    payload = decode_access_token(token)
    if not payload:
        return None
    user_id = int(payload.get("sub", 0))
    result = await db.execute(select(Utilisateur).where(Utilisateur.id == user_id))
    user = result.scalar_one_or_none()
    return user


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    # Validation mot de passe trop long (limite bcrypt = 72 bytes)
    if len(body.password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Le mot de passe est trop long (maximum 72 caractères)."
        )
    try:
        user = await register_user(db, body.nom, body.email, body.password, body.role)
    except ValueError as e:
        msg = str(e)
        if "already registered" in msg:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cette adresse e-mail est déjà utilisée. Veuillez vous connecter."
            )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    token = generate_token(user)
    return TokenResponse(access_token=token, user_id=user.id, nom=user.nom, role=user.role)


@router.post("/login", response_model=TokenResponse)
async def login(form: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
    user = await authenticate_user(db, form.username, form.password)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email ou mot de passe incorrect")
    token = generate_token(user)
    return TokenResponse(access_token=token, user_id=user.id, nom=user.nom, role=user.role)


@router.get("/me", response_model=UserOut)
async def me(current_user: Optional[Utilisateur] = Depends(get_current_user)):
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalide ou expiré. Veuillez vous reconnecter.",
        )
    return current_user
