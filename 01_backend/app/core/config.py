# File: backend/app/core/config.py
import os
import warnings
from dotenv import load_dotenv

load_dotenv()

_INSECURE_DEFAULT_KEY = "changeme-in-production-use-32-char-key"


class Settings:
    APP_NAME: str = "EnergyInvoice Checker : Extraction OCR et Détection d'Anomalies de Factures d'Énergie"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"

    DATABASE_URL: str = os.getenv("DATABASE_URL", "")

    # JWT
    SECRET_KEY: str = os.getenv("SECRET_KEY", _INSECURE_DEFAULT_KEY)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24h

    # Upload
    MAX_FILE_SIZE_MB: int = 20
    ALLOWED_EXTENSIONS: set = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}

    def __post_init__(self) -> None:
        if not self.DATABASE_URL:
            raise RuntimeError("DATABASE_URL n'est pas définie dans le fichier .env")
        if self.SECRET_KEY == _INSECURE_DEFAULT_KEY and not self.DEBUG:
            warnings.warn(
                "⚠️  SECRET_KEY utilise la valeur par défaut non sécurisée. "
                "Définissez une clé forte dans votre .env (production).",
                stacklevel=2,
            )


settings = Settings()

