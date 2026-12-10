# File: backend/app/models/__init__.py
# Exporte tous les modèles pour que SQLAlchemy les découvre automatiquement

from app.models.user import Utilisateur
from app.models.document import Document
from app.models.extraction import Facture, LigneFacture, LotTraitement

__all__ = ["Utilisateur", "Document", "Facture", "LigneFacture", "LotTraitement"]
