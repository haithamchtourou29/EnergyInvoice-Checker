# File: backend/app/models/extraction.py
from sqlalchemy import Integer, Text, Numeric, Boolean, ForeignKey, func, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import JSONB
from app.core.database import Base
from datetime import datetime
from decimal import Decimal


class Facture(Base):
    __tablename__ = "factures"

    id:                 Mapped[int]  = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id:        Mapped[int]  = mapped_column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)

    # Métadonnées
    numero_facture:     Mapped[str | None]      = mapped_column(Text, nullable=True)
    date_facture:       Mapped[str | None]      = mapped_column(Text, nullable=True)
    vendeur:            Mapped[str | None]      = mapped_column(Text, nullable=True)
    client:             Mapped[str | None]      = mapped_column(Text, nullable=True)
    iban:               Mapped[str | None]      = mapped_column(Text, nullable=True)

    # Montants
    sous_total:         Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)
    taxe:               Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)
    remise:             Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)
    total:              Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)

    # Validation
    score_confiance:    Mapped[Decimal]         = mapped_column(Numeric(4, 3), nullable=False, default=0.0)
    statut_validation:  Mapped[str]             = mapped_column(Text, nullable=False, default="en_attente")
    resume_validation:  Mapped[str | None]      = mapped_column(Text, nullable=True)
    avertissements:     Mapped[list | None]     = mapped_column(JSONB, nullable=True)

    # Méta-traitement
    extracteur_utilise: Mapped[str | None]      = mapped_column(Text, nullable=True)
    temps_traitement_s: Mapped[Decimal | None]  = mapped_column(Numeric(8, 2), nullable=True)

    created_at:         Mapped[datetime]        = mapped_column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at:         Mapped[datetime]        = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relations
    document:   Mapped["Document"]          = relationship("Document", back_populates="facture")
    lignes:     Mapped[list["LigneFacture"]] = relationship("LigneFacture", back_populates="facture", cascade="all, delete-orphan")
    
    # Traçabilité (Phase 2)
    document_lineage: Mapped[dict | None]   = mapped_column(JSONB, nullable=True)

    # Consensus Multi-Moteurs (Phase 3)
    document_consensus: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class LigneFacture(Base):
    __tablename__ = "lignes_facture"

    id:             Mapped[int]  = mapped_column(Integer, primary_key=True, autoincrement=True)
    facture_id:     Mapped[int]  = mapped_column(Integer, ForeignKey("factures.id", ondelete="CASCADE"), nullable=False)
    numero_ligne:   Mapped[int]  = mapped_column(Integer, nullable=False)

    description:    Mapped[str | None]      = mapped_column(Text, nullable=True)
    quantite:       Mapped[Decimal | None]  = mapped_column(Numeric(12, 4), nullable=True)
    prix_unitaire:  Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)
    montant_ht:     Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)
    taux_tva:       Mapped[Decimal | None]  = mapped_column(Numeric(6, 2), nullable=True)
    montant_tva:    Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)
    montant_ttc:    Mapped[Decimal | None]  = mapped_column(Numeric(15, 3), nullable=True)
    donnees_brutes: Mapped[dict | None]     = mapped_column(JSONB, nullable=True)

    valide:         Mapped[bool]            = mapped_column(Boolean, nullable=False, default=True)
    note_ligne:     Mapped[str | None]      = mapped_column(Text, nullable=True)

    # Relation
    facture: Mapped["Facture"] = relationship("Facture", back_populates="lignes")


class LotTraitement(Base):
    __tablename__ = "lots_traitement"

    id:             Mapped[int]          = mapped_column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id: Mapped[int | None]   = mapped_column(Integer, ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True)
    nom_lot:        Mapped[str]          = mapped_column(Text, nullable=False)
    nb_fichiers:    Mapped[int]          = mapped_column(Integer, nullable=False, default=0)
    nb_valides:     Mapped[int]          = mapped_column(Integer, nullable=False, default=0)
    nb_a_verifier:  Mapped[int]          = mapped_column(Integer, nullable=False, default=0)
    nb_echecs:      Mapped[int]          = mapped_column(Integer, nullable=False, default=0)
    score_moyen:    Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    created_at:     Mapped[datetime]     = mapped_column(TIMESTAMP(timezone=True), server_default=func.now())

    # Relations
    utilisateur: Mapped["Utilisateur | None"] = relationship("Utilisateur", back_populates="lots")
