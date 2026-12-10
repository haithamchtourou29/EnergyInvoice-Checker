# File: backend/app/models/document.py
from sqlalchemy import Integer, Text, ForeignKey, func, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base
from datetime import datetime


class Document(Base):
    __tablename__ = "documents"

    id:             Mapped[int]  = mapped_column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True)
    nom_fichier:    Mapped[str]  = mapped_column(Text, nullable=False)
    chemin_fichier: Mapped[str]  = mapped_column(Text, nullable=False)
    taille_octets:  Mapped[int | None]  = mapped_column(Integer, nullable=True)
    type_mime:      Mapped[str | None]  = mapped_column(Text, nullable=True)
    statut:         Mapped[str]  = mapped_column(Text, nullable=False, default="en_attente")
    created_at:     Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now())

    # Relations
    facture:        Mapped["Facture | None"] = relationship("Facture", back_populates="document", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    utilisateur:    Mapped["Utilisateur | None"] = relationship("Utilisateur", back_populates="documents")
