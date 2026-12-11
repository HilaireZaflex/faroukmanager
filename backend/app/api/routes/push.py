"""Notifications push (PWA) : clé publique VAPID et abonnements des appareils."""
import base64
import unicodedata
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session

from app.api.routes.auth import get_current_user
from app.core.database import get_db
from app.models.prospect_extras import Notification, NotifChannel, NotifStatus
from app.models.push import PushSubscription, PushVapid
from app.models.user import User

router = APIRouter()

# Limites du formulaire admin : assez larges pour un message utile, assez
# courtes pour rester lisibles sur l'écran de verrouillage d'un téléphone.
MAX_TITRE = 120
MAX_MESSAGE = 500

# Valeurs d'audience qui désignent « tout le monde » (le frontend envoie « tous »).
AUDIENCES_TOUS = {"", "tous", "toutes", "tout", "all", "tous_les_utilisateurs"}


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _vapid_keys(db: Session) -> PushVapid:
    """Récupère (ou génère) la paire de clés VAPID."""
    row = db.query(PushVapid).first()
    if row:
        return row
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    cle = ec.generate_private_key(ec.SECP256R1())
    privee = cle.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    publique = cle.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    row = PushVapid(private_key=privee, public_key=_b64url(publique))
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class AbonnementIn(BaseModel):
    endpoint: str
    p256dh: str
    auth: str
    user_agent: str | None = None


class DesabonnementIn(BaseModel):
    endpoint: str


class DiffusionPushIn(BaseModel):
    """Corps de la diffusion admin : un titre, un message et une audience."""
    titre: str
    message: str
    audience: str = "tous"
    url: str | None = None
    tag: str | None = None


def _verifier_admin(current_user: User) -> None:
    """Même contrôle de rôle que /push/test/{user_id} : diffusion réservée à l'admin."""
    role = str(getattr(current_user, "role", "")).split(".")[-1].lower()
    if role != "admin":
        raise HTTPException(403, "Réservé à l'administrateur.")


def _normaliser_texte(valeur) -> str:
    """Minuscules, sans accents ni ponctuation : « Téléconseillère » → « teleconseillere »."""
    texte = unicodedata.normalize("NFD", str(valeur or ""))
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    return "_".join(texte.lower().replace(".", " ").split())


def _normaliser_role(valeur) -> str:
    """« UserRole.ADMIN », « Admin » et « admin » désignent le même rôle."""
    texte = str(valeur or "").strip()
    if "." in texte:
        texte = texte.rsplit(".", 1)[-1]
    return _normaliser_texte(texte)


def _destinataires(db: Session, audience: str):
    """Utilisateurs actifs de l'audience demandée.

    `audience` est déjà normalisée : « tous » (toutes les valeurs de
    AUDIENCES_TOUS) ou un identifiant de rôle (superviseur, developpeur…).
    La comparaison ignore la casse, les accents et le préfixe « UserRole. ».
    """
    utilisateurs = (
        db.query(User)
        .filter(User.is_active.is_(True))
        .order_by(User.id)
        .all()
    )
    if audience in AUDIENCES_TOUS:
        return utilisateurs
    return [u for u in utilisateurs if _normaliser_role(u.role) == audience]


def _filtre_broadcast():
    """Marqueur d'une diffusion, portable SQLite comme PostgreSQL.

    Nos envois posent `template = "broadcast:<audience>"` ; pour les lignes
    créées autrement, on se rabat sur la présence de `"type": "BROADCAST"` dans
    le payload (cast en texte : aucun opérateur JSON spécifique au SGBD).
    """
    return or_(
        Notification.template.like("broadcast%"),
        cast(Notification.payload, String).like('%"BROADCAST"%'),
    )


@router.get("/push/public-key")
def public_key(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Clé publique VAPID, nécessaire au navigateur pour s'abonner."""
    return {"public_key": _vapid_keys(db).public_key}


@router.post("/push/subscribe")
def subscribe(body: AbonnementIn, db: Session = Depends(get_db),
              current_user: User = Depends(get_current_user)):
    """Enregistre (ou met à jour) l'appareil de l'utilisateur."""
    if not body.endpoint or not body.p256dh or not body.auth:
        raise HTTPException(400, "Abonnement incomplet.")
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == body.endpoint).first()
    if row:
        row.user_id = current_user.id
        row.p256dh = body.p256dh
        row.auth = body.auth
        row.user_agent = body.user_agent
    else:
        row = PushSubscription(
            user_id=current_user.id, endpoint=body.endpoint, p256dh=body.p256dh,
            auth=body.auth, user_agent=body.user_agent,
        )
        db.add(row)
    db.commit()
    return {"success": True, "id": row.id}


@router.post("/push/unsubscribe")
def unsubscribe(body: DesabonnementIn, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)):
    db.query(PushSubscription).filter(
        PushSubscription.endpoint == body.endpoint,
        PushSubscription.user_id == current_user.id,
    ).delete()
    db.commit()
    return {"success": True}


@router.post("/push/test")
def tester(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Envoie une notification de test aux appareils de l'utilisateur connecté."""
    from app.services.push_service import envoyer_push_sync

    appareils = db.query(func.count(PushSubscription.id)).filter(
        PushSubscription.user_id == current_user.id).scalar() or 0
    if appareils == 0:
        raise HTTPException(400, "Aucun appareil abonné : activez d'abord les notifications.")

    resultat = envoyer_push_sync(
        current_user.id,
        titre="🔔 Farouk Manager — test",
        message="Les notifications fonctionnent sur cet appareil. Vous serez prévenu des visites, décisions et activations.",
        url="/m/profil",
        tag="test",
    )
    if resultat["envoyes"] == 0:
        detail = resultat["erreurs"][0] if resultat["erreurs"] else "Le service de notification a refusé l'envoi."
        raise HTTPException(502, f"Envoi impossible : {detail}")
    return {"success": True, "appareils": appareils, "envoyes": resultat["envoyes"]}


@router.post("/push/test/{user_id}")
def tester_pour(user_id: int, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)):
    """Support : envoie un test aux appareils d'un utilisateur (admin uniquement)."""
    role = str(getattr(current_user, "role", "")).split(".")[-1].lower()
    if role != "admin":
        raise HTTPException(403, "Réservé à l'administrateur.")

    from app.services.push_service import envoyer_push_sync

    appareils = db.query(func.count(PushSubscription.id)).filter(
        PushSubscription.user_id == user_id).scalar() or 0
    if appareils == 0:
        raise HTTPException(400, f"Aucun appareil abonné pour l'utilisateur {user_id}.")

    resultat = envoyer_push_sync(
        user_id,
        titre="🔔 Farouk Manager — test",
        message="Test envoyé par l'administrateur : les notifications fonctionnent sur cet appareil.",
        url="/m/profil",
        tag="test-admin",
    )
    return {
        "success": resultat["envoyes"] > 0,
        "appareils": appareils,
        "envoyes": resultat["envoyes"],
        "erreurs": resultat["erreurs"],
    }


@router.get("/push/status")
def statut(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Nombre d'appareils abonnés pour cet utilisateur (et au total)."""
    from app.services.push_service import moteur_disponible

    miens = db.query(func.count(PushSubscription.id)).filter(
        PushSubscription.user_id == current_user.id).scalar() or 0
    total = db.query(func.count(PushSubscription.id)).scalar() or 0
    return {
        "mes_appareils": miens,
        "total_abonnements": total,
        "moteur_push": moteur_disponible(),
    }


@router.post("/push/broadcast")
def diffuser(body: DiffusionPushIn, db: Session = Depends(get_db),
             current_user: User = Depends(get_current_user)):
    """Envoie une notification push à tous les appareils d'une audience (admin).

    Chaque destinataire reçoit aussi une ligne dans la cloche de l'application
    (canal IN_APP, payload BROADCAST) : la notification reste consultable même
    si aucun appareil n'est abonné ou si le push échoue.
    """
    _verifier_admin(current_user)

    titre = (body.titre or "").strip()
    message = (body.message or "").strip()
    if not titre or not message:
        raise HTTPException(400, "Le titre et le message sont obligatoires.")
    if len(titre) > MAX_TITRE:
        raise HTTPException(
            400, f"Le titre ne doit pas dépasser {MAX_TITRE} caractères.")
    if len(message) > MAX_MESSAGE:
        raise HTTPException(
            400, f"Le message ne doit pas dépasser {MAX_MESSAGE} caractères.")

    audience = _normaliser_role(body.audience)
    if audience in AUDIENCES_TOUS:
        audience = "tous"
    lien = (body.url or "").strip() or "/m/accueil"
    etiquette = (body.tag or "").strip() or None

    utilisateurs = _destinataires(db, audience)
    identifiants = [u.id for u in utilisateurs]

    # Une seule date pour toute la diffusion : l'historique peut ainsi regrouper
    # les lignes d'un même envoi sans ambiguïté.
    maintenant = datetime.utcnow()
    for utilisateur in utilisateurs:
        db.add(Notification(
            recipient_user_id=utilisateur.id,
            channel=NotifChannel.IN_APP,
            status=NotifStatus.PENDING,
            title=titre,
            message=message,
            link=lien,
            # Marqueur de regroupement pour /push/broadcast/historique.
            template=f"broadcast:{audience}",
            payload={
                "type": "BROADCAST",
                "url": lien,
                "audience": audience,
                "tag": etiquette,
            },
            created_at=maintenant,
        ))
    if identifiants:
        db.commit()

    from app.services.push_service import envoyer_push_multi

    resultat = envoyer_push_multi(
        identifiants,
        titre=titre,
        message=message,
        url=lien,
        tag=etiquette,
    )

    return {
        "success": True,
        "destinataires": len(identifiants),
        "appareils": resultat["appareils"],
        "envoyes": resultat["envoyes"],
        "echecs": resultat["echecs"],
    }


@router.get("/push/broadcast/historique")
def historique_diffusion(limit: int = 20, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Dernières diffusions, une entrée par envoi (et non par destinataire).

    Les lignes d'une diffusion partagent le même `created_at` : on regroupe donc
    par titre + date. Le filtre est volontairement portable (SQLite comme
    PostgreSQL) : le marqueur `template` de nos envois ou, pour les lignes
    créées autrement, la présence de `"type": "BROADCAST"` dans le payload.
    """
    _verifier_admin(current_user)

    try:
        limite = int(limit)
    except (TypeError, ValueError):
        limite = 20
    limite = max(1, min(limite, 100))

    lignes = (
        db.query(
            Notification.title.label("titre"),
            Notification.created_at.label("date"),
            func.count(Notification.id).label("destinataires"),
        )
        .filter(_filtre_broadcast())
        .group_by(Notification.title, Notification.created_at)
        .order_by(Notification.created_at.desc())
        .limit(limite)
        .all()
    )

    historique = []
    for ligne in lignes:
        # Un représentant du groupe : message, audience et lien y sont identiques
        # pour tous les destinataires d'une même diffusion.
        exemple = (
            db.query(Notification)
            .filter(
                Notification.title == ligne.titre,
                Notification.created_at == ligne.date,
                _filtre_broadcast(),
            )
            .first()
        )
        payload = (exemple.payload if exemple else None) or {}
        modele = (exemple.template if exemple else None) or "broadcast"
        audience = payload.get("audience") or (
            modele.split(":", 1)[1] if ":" in modele else "tous"
        )
        historique.append({
            "titre": ligne.titre,
            "message": (exemple.message if exemple else "") or "",
            "audience": audience or "tous",
            "date": ligne.date.isoformat() if ligne.date else None,
            "destinataires": int(ligne.destinataires or 0),
        })
    return historique
