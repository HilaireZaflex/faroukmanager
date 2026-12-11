"""Rapports de visite des PDV — PWA superviseur.

Écrans « Urgence » (PDV en baisse) et « Alertes » (PDV inactifs) : le
superviseur saisit un commentaire de visite, prend la position GPS du
téléphone, enregistre le rapport et consulte l'historique du PDV.

Périmètre : un superviseur ne voit / n'alimente que les PDV dont le champ
`superviseur` correspond à son périmètre (`get_pdv_filters`). Un gestionnaire
est limité à son portefeuille. Les rôles admin / manager / rc / conformité
voient tout.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.api.routes.auth import get_current_user, get_pdv_filters
from app.models.user import User
from app.models.pdv import PDV
from app.models.pdv_visite import PdvVisite

router = APIRouter()

TYPES_VALIDES = {"URGENCE", "INACTIF", "AUTRE"}
ROLES_GLOBAUX = {"admin", "manager", "rc", "conformite"}
LIBELLES_TYPES = {"URGENCE": "Urgence", "INACTIF": "PDV inactif", "AUTRE": "Autre"}


class VisitePdvIn(BaseModel):
    """Corps du POST /visites-pdv."""

    pdv_id: int
    type: Optional[str] = None
    commentaire: Optional[str] = ""
    latitude: Optional[float] = None
    longitude: Optional[float] = None


# ─── Helpers ────────────────────────────────────────────────────────────────

def _role(user: User) -> str:
    return str(getattr(user, "role", "") or "").lower().replace("userrole.", "").strip()


def _meme_personne(a: Optional[str], b: Optional[str]) -> bool:
    """Compare deux noms de façon tolérante à l'ordre et à la casse.

    Les PDV stockent parfois « PRENOM NOM », parfois « NOM PRENOM » ; on
    compare donc les ensembles de mots, sans jamais accepter un nom vide.
    """
    mots_a = {t for t in (a or "").upper().split() if t}
    mots_b = {t for t in (b or "").upper().split() if t}
    return bool(mots_a) and mots_a == mots_b


def verifier_perimetre(pdv: PDV, user: User) -> None:
    """403 si le PDV n'est pas dans le périmètre de l'utilisateur connecté.

    - admin / manager / rc / conformité : tout le réseau ;
    - superviseur : uniquement les PDV dont `superviseur` est son nom
      (`get_pdv_filters`) ;
    - gestionnaire : uniquement son portefeuille (l'écran « Urgence »
      regroupé par superviseur lui expose aussi le bouton de rapport) ;
    - tout autre rôle : 403.
    """
    role = _role(user)
    if role in ROLES_GLOBAUX:
        return
    filtre = get_pdv_filters(user) or {}
    if role == "superviseur":
        attendu = (filtre.get("superviseur") or "").strip()
        if attendu and _meme_personne(pdv.superviseur, attendu):
            return
        raise HTTPException(
            status_code=403,
            detail="Ce PDV n'est pas dans votre périmètre.",
        )
    if role == "gestionnaire":
        attendu = (filtre.get("gestionnaire") or "").strip()
        if attendu and _meme_personne(pdv.gestionnaire, attendu):
            return
        raise HTTPException(
            status_code=403,
            detail="Ce PDV n'est pas dans votre périmètre.",
        )
    raise HTTPException(
        status_code=403,
        detail="Accès non autorisé aux rapports de visite.",
    )


def _nom_auteur(user: Optional[User]) -> Optional[str]:
    """« PRENOM NOM » en majuscules, tel qu'affiché dans l'application."""
    if user is None:
        return None
    nom = f"{user.prenom or ''} {user.nom or ''}".strip()
    return nom.upper() or None


def _serialiser(visite: PdvVisite) -> dict:
    pdv = visite.pdv
    auteur = visite.user
    return {
        "id": visite.id,
        "pdv_id": visite.pdv_id,
        "pdv_nom": pdv.nom if pdv else None,
        "numero_pdv": pdv.numero_pdv if pdv else None,
        "user_id": visite.user_id,
        "auteur": _nom_auteur(auteur),
        "role_auteur": _role(auteur) if auteur is not None else None,
        "type": visite.type or "AUTRE",
        "type_libelle": LIBELLES_TYPES.get(visite.type or "AUTRE", "Autre"),
        "commentaire": visite.commentaire or "",
        "latitude": visite.latitude,
        "longitude": visite.longitude,
        "created_at": visite.created_at.isoformat() if visite.created_at else None,
    }


def _charger_pdv(db: Session, pdv_id: int) -> PDV:
    pdv = db.query(PDV).filter(PDV.id == pdv_id).first()
    if not pdv:
        raise HTTPException(status_code=404, detail="PDV introuvable.")
    return pdv


# ─── Endpoints ──────────────────────────────────────────────────────────────

@router.post("/visites-pdv")
def creer_visite(
    payload: VisitePdvIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enregistre un rapport de visite (commentaire et/ou coordonnées GPS)."""
    pdv = _charger_pdv(db, payload.pdv_id)
    verifier_perimetre(pdv, current_user)

    commentaire = (payload.commentaire or "").strip()
    latitude = payload.latitude
    longitude = payload.longitude

    if (latitude is None) != (longitude is None):
        raise HTTPException(
            status_code=400,
            detail="Fournissez la latitude ET la longitude, ou aucune des deux.",
        )
    if latitude is not None and not (-90.0 <= latitude <= 90.0):
        raise HTTPException(status_code=400, detail="Latitude invalide (entre -90 et 90).")
    if longitude is not None and not (-180.0 <= longitude <= 180.0):
        raise HTTPException(status_code=400, detail="Longitude invalide (entre -180 et 180).")

    a_geo = latitude is not None and longitude is not None
    if not commentaire and not a_geo:
        raise HTTPException(
            status_code=400,
            detail="Saisissez un commentaire ou prenez votre position GPS.",
        )

    type_visite = (payload.type or "AUTRE").strip().upper() or "AUTRE"
    if type_visite not in TYPES_VALIDES:
        raise HTTPException(
            status_code=400,
            detail="Type de visite invalide (URGENCE, INACTIF ou AUTRE).",
        )

    visite = PdvVisite(
        pdv_id=pdv.id,
        user_id=current_user.id,
        type=type_visite,
        commentaire=commentaire or None,
        latitude=latitude,
        longitude=longitude,
    )
    db.add(visite)
    db.commit()
    db.refresh(visite)
    visite.pdv = pdv
    visite.user = current_user
    return _serialiser(visite)


@router.get("/visites-pdv/mes-visites")
def mes_visites(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Derniers rapports de visite saisis par l'utilisateur connecté."""
    items = (
        db.query(PdvVisite)
        .options(joinedload(PdvVisite.pdv), joinedload(PdvVisite.user))
        .filter(PdvVisite.user_id == current_user.id)
        .order_by(desc(PdvVisite.created_at), desc(PdvVisite.id))
        .limit(limit)
        .all()
    )
    return {"count": len(items), "visites": [_serialiser(v) for v in items]}


@router.get("/visites-pdv")
def lister_visites(
    pdv_id: int = Query(..., description="Identifiant du PDV"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rapports de visite d'un PDV, du plus récent au plus ancien (50 max)."""
    pdv = _charger_pdv(db, pdv_id)
    verifier_perimetre(pdv, current_user)

    items = (
        db.query(PdvVisite)
        .options(joinedload(PdvVisite.pdv), joinedload(PdvVisite.user))
        .filter(PdvVisite.pdv_id == pdv.id)
        .order_by(desc(PdvVisite.created_at), desc(PdvVisite.id))
        .limit(50)
        .all()
    )
    return {
        "pdv_id": pdv.id,
        "pdv_nom": pdv.nom,
        "numero_pdv": pdv.numero_pdv,
        "count": len(items),
        "visites": [_serialiser(v) for v in items],
    }
