from sqlalchemy import Column, Integer, String, Text, Float, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from app.core.database import Base


class PdvVisite(Base):
    """Rapport de visite d'un PDV saisi depuis le terrain (PWA superviseur).

    Utilisé par les écrans mobiles « Urgence » (PDV en baisse) et
    « Alertes » (PDV inactifs) : commentaire de visite + position GPS.
    """

    __tablename__ = "pdv_visites"

    id = Column(Integer, primary_key=True, index=True)
    pdv_id = Column(Integer, ForeignKey("pdvs.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # URGENCE | INACTIF | AUTRE
    type = Column(String(20), default="AUTRE")
    commentaire = Column(Text, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    pdv = relationship("PDV")
    user = relationship("User")
