"""Envoi des notifications push (Web Push / VAPID).

Le principe : chaque appareil abonné possède un « endpoint » chez le service de
push du navigateur (Google, Apple, Mozilla…). On chiffre le message avec la clé
VAPID du serveur et on le POSTe sur cet endpoint ; le navigateur le remet au
service worker, qui affiche la notification — même si l'application est fermée.

L'envoi se fait dans un fil séparé : une notification ne doit jamais ralentir
(ou faire échouer) la requête métier qui la déclenche.
"""
import json
import logging
import threading
from typing import Optional

logger = logging.getLogger(__name__)

# Adresse de contact exigée par la norme VAPID (le service de push peut s'en
# servir en cas d'abus). Le domaine suffit, aucun envoi de courriel n'est fait.
VAPID_SUBJECT = "mailto:admin@faroukdistribution.com"

# Au-delà de 24 h, une notification de terrain n'a plus d'intérêt.
TTL_SECONDES = 24 * 3600


def _cle_privee_webpush(pem: str) -> str:
    """Convertit la clé stockée (PEM PKCS8) au format attendu par py-vapid.

    py-vapid n'accepte que la valeur scalaire brute encodée en base64url (ou un
    PEM « EC PRIVATE KEY » selon les versions). Notre clé est conservée en PEM
    PKCS8 : on en extrait la valeur privée, sans changer la paire de clés — les
    abonnements déjà enregistrés sur les téléphones restent donc valides.
    """
    if not pem:
        return ""
    texte = pem.strip()
    if "BEGIN" not in texte:
        # Déjà au format brut (base64url) : on le garde tel quel.
        return texte
    from cryptography.hazmat.primitives import serialization
    import base64 as _base64

    cle = serialization.load_pem_private_key(texte.encode(), password=None)
    brut = cle.private_numbers().private_value.to_bytes(32, "big")
    return _base64.urlsafe_b64encode(brut).decode().rstrip("=")


def _resume(texte: str, maximum: int = 170) -> str:
    """Message court pour l'écran de verrouillage : une phrase, sans sauts de ligne."""
    if not texte:
        return ""
    une_ligne = " ".join(str(texte).split())
    if len(une_ligne) <= maximum:
        return une_ligne
    return une_ligne[: maximum - 1].rstrip() + "…"


def _url_depuis_payload(payload: Optional[dict], prospect_id: Optional[int] = None) -> str:
    """Écran à ouvrir quand l'utilisateur touche la notification."""
    payload = payload or {}
    if prospect_id:
        return f"/m/prospect/{prospect_id}"
    if payload.get("url"):
        return str(payload["url"])
    etape = payload.get("etape")
    if etape == 3:
        return "/m/prospection?filtre=EN_VISITE"
    if etape in (4, 5):
        return "/m/prospection"
    if payload.get("reclamation_id"):
        return f"/m/reclamation/{payload['reclamation_id']}"
    return "/m/prospection"


def _envoyer_abonnements(db, abonnements, charge: dict, diagnostic: list = None) -> int:
    """Envoie la charge utile à une liste d'abonnements. Renvoie le nombre d'envois réussis.

    La session `db` est fournie par l'appelant : l'envoi unitaire et la diffusion
    partagent ainsi la même logique (clés VAPID lues une fois, appareils expirés
    supprimés au passage) sans multiplier les connexions.
    """
    from app.models.push import PushVapid

    envoyes = 0
    if not abonnements:
        return 0

    cles = db.query(PushVapid).first()
    if not cles or not cles.private_key:
        logger.warning("Push : aucune clé VAPID en base, envoi ignoré.")
        return 0

    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        logger.warning("Push : pywebpush absent, envoi ignoré.")
        if diagnostic is not None:
            diagnostic.append("pywebpush n'est pas installé sur le serveur.")
        return 0

    corps = json.dumps(charge, ensure_ascii=False)
    for abonnement in abonnements:
        try:
            webpush(
                subscription_info={
                    "endpoint": abonnement.endpoint,
                    "keys": {"p256dh": abonnement.p256dh, "auth": abonnement.auth},
                },
                data=corps,
                vapid_private_key=_cle_privee_webpush(cles.private_key),
                vapid_claims={"sub": VAPID_SUBJECT},
                ttl=TTL_SECONDES,
            )
            envoyes += 1
        except WebPushException as erreur:
            statut = getattr(getattr(erreur, "response", None), "status_code", None)
            # 404 / 410 : l'appareil n'existe plus (désinstallé, abonnement
            # expiré). On le retire pour ne pas réessayer indéfiniment.
            if statut in (404, 410):
                db.delete(abonnement)
                db.commit()
                logger.info("Push : appareil expiré supprimé (%s).", statut)
            else:
                logger.warning("Push : échec d'envoi (statut %s) : %s", statut, erreur)
                if diagnostic is not None:
                    diagnostic.append(f"Statut {statut} : {str(erreur)[:300]}")
        except Exception as erreur:  # réseau, chiffrement, etc.
            logger.warning("Push : erreur inattendue : %s", erreur)
            if diagnostic is not None:
                diagnostic.append(f"Erreur : {str(erreur)[:300]}")
    return envoyes


def _envoyer_vers(user_id: int, charge: dict, diagnostic: list = None) -> int:
    """Envoie la charge utile à tous les appareils d'un utilisateur. Renvoie le nombre d'envois réussis."""
    from app.core.database import SessionLocal
    from app.models.push import PushSubscription

    db = SessionLocal()
    try:
        abonnements = (
            db.query(PushSubscription)
            .filter(PushSubscription.user_id == user_id)
            .all()
        )
        if not abonnements:
            return 0
        return _envoyer_abonnements(db, abonnements, charge, diagnostic)
    except Exception as erreur:
        logger.warning("Push : envoi impossible : %s", erreur)
        return 0
    finally:
        db.close()


def envoyer_push(user_id: int, *, titre: str, message: str,
                 url: Optional[str] = None, tag: Optional[str] = None,
                 prospect_id: Optional[int] = None,
                 payload: Optional[dict] = None) -> None:
    """Programme l'envoi d'une notification push (non bloquant)."""
    charge = {
        "title": titre,
        "body": _resume(message),
        "url": url or _url_depuis_payload(payload, prospect_id),
        "tag": tag,
    }
    fil = threading.Thread(target=_envoyer_vers, args=(user_id, charge), daemon=True)
    fil.start()


def envoyer_push_sync(user_id: int, *, titre: str, message: str,
                      url: Optional[str] = None, tag: Optional[str] = None) -> dict:
    """Envoi immédiat (endpoint de test). Renvoie le détail utile au diagnostic."""
    charge = {
        "title": titre,
        "body": _resume(message),
        "url": url or "/m/accueil",
        "tag": tag,
    }
    erreurs = []
    envoyes = _envoyer_vers(user_id, charge, diagnostic=erreurs)
    return {"envoyes": envoyes, "erreurs": erreurs}


def envoyer_push_multi(user_ids, *, titre: str, message: str,
                       url: Optional[str] = None, tag: Optional[str] = None) -> dict:
    """Diffusion immédiate à plusieurs utilisateurs (panneau admin).

    Tous les appareils sont lus puis servis dans une seule session. Un appareil
    expiré (404/410) est supprimé sans interrompre la diffusion : les autres
    destinataires reçoivent bien la notification.

    Renvoie {"appareils": int, "envoyes": int, "echecs": int, "erreurs": list}.
    """
    from app.core.database import SessionLocal
    from app.models.push import PushSubscription

    identifiants = []
    for identifiant in user_ids or []:
        try:
            valeur = int(identifiant)
        except (TypeError, ValueError):
            continue
        if valeur not in identifiants:
            identifiants.append(valeur)

    resultat = {"appareils": 0, "envoyes": 0, "echecs": 0, "erreurs": []}
    if not identifiants:
        return resultat

    charge = {
        "title": titre,
        "body": _resume(message),
        "url": url or "/m/accueil",
        "tag": tag,
    }

    db = SessionLocal()
    try:
        abonnements = (
            db.query(PushSubscription)
            .filter(PushSubscription.user_id.in_(identifiants))
            .all()
        )
        resultat["appareils"] = len(abonnements)
        resultat["envoyes"] = _envoyer_abonnements(
            db, abonnements, charge, resultat["erreurs"])
        resultat["echecs"] = max(0, resultat["appareils"] - resultat["envoyes"])
        return resultat
    except Exception as erreur:
        logger.warning("Push : diffusion impossible : %s", erreur)
        resultat["echecs"] = max(
            0, resultat["appareils"] - resultat["envoyes"])
        resultat["erreurs"].append(f"Diffusion interrompue : {str(erreur)[:300]}")
        return resultat
    finally:
        db.close()


def moteur_disponible() -> bool:
    """Vrai si la bibliothèque d'envoi Web Push est installée sur le serveur."""
    try:
        import pywebpush  # noqa: F401
        return True
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────────────────────
# File d'attente « après commit »
#
# Une notification ne doit partir que si la transaction qui la justifie est
# réellement validée : inutile d'alerter un développeur pour un prospect dont
# l'enregistrement a échoué. On met donc les envois en attente sur la session,
# et SQLAlchemy les déclenche une fois le commit effectué.
# ─────────────────────────────────────────────────────────────────────────────
def _apres_commit(session):
    taches = session.info.pop("_fm_push_a_envoyer", None)
    if not taches:
        return
    for tache in taches:
        try:
            envoyer_push(**tache)
        except Exception as erreur:
            logger.warning("Push : mise en file impossible : %s", erreur)


def _installer_ecouteur():
    from sqlalchemy import event
    from app.core.database import SessionLocal

    if getattr(SessionLocal, "_fm_push_ecoute", False):
        return
    event.listen(SessionLocal, "after_commit", _apres_commit)
    SessionLocal._fm_push_ecoute = True


def programmer_push(db, *, user_id, titre, message, url=None, tag=None,
                    prospect_id=None, payload=None) -> None:
    """Programme un envoi qui ne partira qu'après la validation de la transaction."""
    if not user_id:
        return
    try:
        _installer_ecouteur()
        db.info.setdefault("_fm_push_a_envoyer", []).append({
            "user_id": user_id,
            "titre": titre,
            "message": message,
            "url": url,
            "tag": tag,
            "prospect_id": prospect_id,
            "payload": payload,
        })
    except Exception as erreur:
        logger.warning("Push : programmation impossible : %s", erreur)


def notifier_push_etape(db, notification) -> None:
    """Envoie le push correspondant à une notification workflow qui vient d'être créée."""
    try:
        payload = notification.payload or {}
        programmer_push(
            db,
            user_id=notification.recipient_user_id,
            titre=notification.title,
            message=notification.message,
            prospect_id=notification.related_prospect_id,
            payload=payload,
            tag=f"prospect-{notification.related_prospect_id}" if notification.related_prospect_id else None,
        )
    except Exception as erreur:
        logger.warning("Push : notification %s non relayée : %s",
                       getattr(notification, "id", "?"), erreur)
