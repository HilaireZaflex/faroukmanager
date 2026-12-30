"""Modèles du module Comptabilité (relevés UV des PDV).

Tables :
- ``comptabilite_imports``      : un import de relevé Excel (un fichier).
- ``comptabilite_lignes_uv``    : les lignes UV rattachées à un PDV connu.
- ``compta_numeros_inconnus``   : quarantaine des numéros de PDV inconnus.
- ``compta_especes``            : opérations en espèces (rentrées / sorties).
- ``compta_audit``              : journal des créations / modifications / etc.
"""
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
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


class ComptaEspece(Base):
    """Opération en espèces : rentrée (RENTREE) ou sortie (SORTIE) de caisse."""

    __tablename__ = "compta_especes"

    id = Column(Integer, primary_key=True, index=True)
    pdv_id = Column(Integer, ForeignKey("pdvs.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    # 'RENTREE' | 'SORTIE'
    type = Column(String(10), nullable=False)
    # Montant FCFA entier (pas de décimales).
    montant = Column(BigInteger, nullable=False)
    # 'ESPECES' | 'BANQUE' | 'CHEQUE'
    mode = Column(String(10), nullable=False)
    nom_banque = Column(String(120), nullable=True)
    num_cheque = Column(String(60), nullable=True)
    num_recu = Column(String(60), nullable=True)
    auteur_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # 'BROUILLON' | 'VALIDE' | 'ANNULEE' ('APPROUVEE' réservé au Lot 3)
    statut = Column(String(20), default="BROUILLON", nullable=False)
    motif = Column(Text, nullable=True)
    modifiable_jusqu_a = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class ComptaJournee(Base):
    """Journée de caisse d'un superviseur (Lot 3 — récupérations + validation).

    Une ligne par (superviseur, date). Les totaux sont recalculés à partir des
    opérations espèces VALIDE du superviseur pour la date. Le gestionnaire
    valide la journée en bloc (APPROUVER / APPROUVER_ECART / REJETER).
    """

    __tablename__ = "compta_journees"
    __table_args__ = (
        UniqueConstraint(
            "superviseur_id", "date", name="uq_compta_journees_sup_date",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    superviseur_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    superviseur_nom = Column(String(200), nullable=False)
    date = Column(Date, nullable=False, index=True)
    solde_declare = Column(BigInteger, nullable=True)
    total_rentrees = Column(BigInteger, default=0)
    total_sorties = Column(BigInteger, default=0)
    solde_especes = Column(BigInteger, default=0)
    nb_operations = Column(Integer, default=0)
    ecart = Column(BigInteger, nullable=True)
    # 'EN_ATTENTE' | 'APPROUVEE' | 'APPROUVEE_ECART' | 'REJETEE'
    statut = Column(String(20), default="EN_ATTENTE", nullable=False)
    motif = Column(Text, nullable=True)
    gestionnaire_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    valide_par_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    date_validation = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False,
    )


class ComptaCaisseSoldeInitial(Base):
    """Solde initial (argent liquide) de la caisse d'un gestionnaire.

    Le solde initial est saisi une seule fois au démarrage avec une date
    précise. Seul l'administrateur peut ensuite le modifier (action tracée
    dans ``compta_audit``).
    """

    __tablename__ = "compta_caisse_soldes_initiaux"
    __table_args__ = (
        UniqueConstraint(
            "gestionnaire_nom", "date_reference",
            name="uq_compta_caisse_solde_init_nom_date",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    gestionnaire_id = Column(
        Integer, ForeignKey("users.id"), nullable=True, index=True,
    )
    gestionnaire_nom = Column(String(200), nullable=False, index=True)
    date_reference = Column(Date, nullable=False)
    # Montant FCFA entier.
    montant = Column(BigInteger, nullable=False, default=0)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False,
    )


class ComptaCaisseMouvement(Base):
    """Mouvement de trésorerie entre caisses.

    - ``REMISE_SUPERVISEUR`` : un superviseur remet de l'argent à un
      gestionnaire (émetteur = superviseur, destinataire = gestionnaire).
    - ``TRANSFERT_GESTIONNAIRE`` : un gestionnaire envoie de l'argent à un
      autre gestionnaire (émetteur = gestionnaire, destinataire = gestionnaire).

    Les mouvements sont créés en ``BROUILLON`` puis validés (application
    automatique immédiate). Ils restent modifiables / annulables pendant
    7 jours (sauf validation par un tiers, override admin tracé).
    """

    __tablename__ = "compta_caisse_mouvements"

    id = Column(Integer, primary_key=True, index=True)
    # 'REMISE_SUPERVISEUR' | 'TRANSFERT_GESTIONNAIRE'
    type = Column(String(30), nullable=False, index=True)
    emetteur_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    emetteur_nom = Column(String(200), nullable=True)
    emetteur_role = Column(String(30), nullable=True)
    destinataire_id = Column(
        Integer, ForeignKey("users.id"), nullable=True, index=True,
    )
    destinataire_nom = Column(String(200), nullable=True)
    date = Column(Date, nullable=False, index=True)
    # Montant FCFA entier.
    montant = Column(BigInteger, nullable=False)
    num_recu = Column(String(60), nullable=True)
    motif = Column(Text, nullable=True)
    # 'BROUILLON' | 'VALIDE' | 'ANNULEE'
    statut = Column(String(20), default="BROUILLON", nullable=False, index=True)
    modifiable_jusqu_a = Column(DateTime, nullable=False)
    auteur_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False,
    )


class ComptaAudit(Base):
    """Journal d'audit des opérations comptables (Lot 2+)."""

    __tablename__ = "compta_audit"

    id = Column(Integer, primary_key=True, index=True)
    table_nom = Column(String(40), nullable=False, index=True)
    enregistrement_id = Column(Integer, nullable=False, index=True)
    # 'CREATE' | 'UPDATE' | 'VALIDATE' | 'CANCEL'
    action = Column(String(20), nullable=False)
    ancienne_valeur = Column(JSON, nullable=True)
    nouvelle_valeur = Column(JSON, nullable=True)
    auteur_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
