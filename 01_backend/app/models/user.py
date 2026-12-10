# File: backend/app/models/user.py
from sqlalchemy import Integer, Text, func, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base
from datetime import datetime


class Utilisateur(Base):
    __tablename__ = "utilisateurs"

    id:             Mapped[int]  = mapped_column(Integer, primary_key=True, autoincrement=True)
    nom:            Mapped[str]  = mapped_column(Text, nullable=False)
    email:          Mapped[str]  = mapped_column(Text, nullable=False, unique=True)
    mot_de_passe:   Mapped[str]  = mapped_column(Text, nullable=False)       # hashé
    role:           Mapped[str]  = mapped_column(Text, nullable=False, default="operateur")
    created_at:     Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at:     Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relations
    documents:  Mapped[list["Document"]] = relationship("Document", back_populates="utilisateur")
    lots:       Mapped[list["LotTraitement"]] = relationship("LotTraitement", back_populates="utilisateur")
