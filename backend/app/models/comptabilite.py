"""Modèles du module Comptabilité (relevés UV des PDV).

Trois tables :
- ``comptabilite_imports``      : un import de relevé Excel (un fichier).
- ``comptabilite_lignes_uv``    : les lignes UV rattachées à un PDV connu.
- ``compta_numeros_inconnus``   : quarantaine des numéros de PDV inconnus.
"""
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.core.database import Base


class ComptaImport(Base):
    __tablename__ = "comptabilite_imports"

    id = Column(Integer, primary_key=True, index=True)
    gestionnaire_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    fichier_nom = Column(String(255), nullable=True)
    hash = Column(String(64), nullable=True, index=True)
    date_import = Column(DateTime, default=datetime.utcnow, nullable=False)
    periode_debut = Column(DateTime, nullable=True)
    periode_fin = Column(DateTime, nullable=True)
    nb_lignes = Column(Integer, default=0)
    nb_doublons = Column(Integer, default=0)
    nb_inconnus = Column(Integer, default=0)
    nb_remplacees = Column(Integer, default=0)
    # 'OK' | 'REMPLACE' | 'ERREUR'
    statut = Column(String(20), default="OK")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    lignes = relationship(
        "ComptaLigneUV",
        back_populates="import_record",
        cascade="all, delete-orphan",
    )
    inconnus = relationship(
        "ComptaNumeroInconnu",
        back_populates="import_record",
        cascade="all, delete-orphan",
    )


class ComptaLigneUV(Base):
    __tablename__ = "comptabilite_lignes_uv"

    id = Column(Integer, primary_key=True, index=True)
    import_id = Column(
        Integer,
        ForeignKey("comptabilite_imports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pdv_id = Column(Integer, ForeignKey("pdvs.id"), nullable=False, index=True)
    numero_pdv = Column(String(100), nullable=True)
    date_heure = Column(DateTime, nullable=False, index=True)
    envoie = Column(BigInteger, default=0)
    retour = Column(BigInteger, default=0)
    solde_uv = Column(BigInteger, default=0)

    import_record = relationship("ComptaImport", back_populates="lignes")


class ComptaNumeroInconnu(Base):
    __tablename__ = "compta_numeros_inconnus"

    id = Column(Integer, primary_key=True, index=True)
    import_id = Column(
        Integer,
        ForeignKey("comptabilite_imports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    numero = Column(String(100), nullable=True, index=True)
    date_heure = Column(DateTime, nullable=True, index=True)
    envoie = Column(BigInteger, default=0)
    retour = Column(BigInteger, default=0)
    # 'A_RATTACHER' | 'RATTACHE'
    statut = Column(String(20), default="A_RATTACHER")
    pdv_rattache_id = Column(Integer, ForeignKey("pdvs.id"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    import_record = relationship("ComptaImport", back_populates="inconnus")
