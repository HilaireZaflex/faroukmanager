"""
Service métier du module Prospection.
====================================
Implémente le workflow complet d'une demande de puce Orange Money,
les transitions d'état autorisées, le calcul des SLA et l'historisation
de toutes les décisions.

Règles métier :
- Multi-puces : NON (un prospect = une seule demande de puce active)
- Réaffectation : OUI (si développeur visiteur refuse, on peut demander
  une 2ème opinion via assign_visit)
- Géolocalisation : OBLIGATOIRE pour valider (latitude + longitude)
- Capital min (non-OM) : 50 000 FCFA (validé dans le schéma)
- SLA recommandés :
    * Visite terrain      : 48h après soumission
    * Décision RC         : 72h après validation développeur
    * Activation puce     : 48h après attribution
"""
from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta

from sqlalchemy.orm import Session
from sqlalchemy import func, or_
from fastapi import HTTPException, status

from app.models.prospect import (
    Prospect,
    ProspectHistory,
    ProspectAttachment,
    ProspectStatus,
    DecisionType,
)
from app.models.user import User, UserRole
from app.models.pdv import PDV, PDVStatut
from app.schemas.prospect import (
    ProspectCreate,
    ProspectUpdate,
    AssignVisitRequest,
    DevDecisionRequest,
    RCDecisionRequest,
    PuceAssignRequest,
    PuceActivateRequest,
    CancelRequest,
)


# ─────────────────────────────────────────────────────────────────────────────
# Constantes SLA
# ─────────────────────────────────────────────────────────────────────────────
SLA_VISIT_HOURS = 48
SLA_RC_DECISION_HOURS = 72
SLA_ACTIVATION_HOURS = 48

# Transitions autorisées (état courant -> états suivants possibles)
ALLOWED_TRANSITIONS: Dict[ProspectStatus, List[ProspectStatus]] = {
    ProspectStatus.NOUVELLE: [
        ProspectStatus.EN_VISITE,
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.EN_VISITE: [
        ProspectStatus.NOUVELLE,          # annulation visite par RC/Admin → retour à NOUVELLE
        ProspectStatus.VALIDEE_DEV,
        ProspectStatus.EN_ATTENTE_RC,     # validation dev → file du RC (étape 4)
        ProspectStatus.REFUSEE_DEV,
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.REFUSEE_DEV: [
        ProspectStatus.EN_VISITE,        # réaffectation 2ème opinion par RC
        ProspectStatus.REFUSEE_RC,       # RC confirme le refus → état terminal
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.VALIDEE_DEV: [
        ProspectStatus.APPROUVEE_RC,
        ProspectStatus.EN_ATTENTE_RC,
        ProspectStatus.REFUSEE_RC,
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.EN_ATTENTE_RC: [
        ProspectStatus.APPROUVEE_RC,
        ProspectStatus.REFUSEE_RC,
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.APPROUVEE_RC: [
        ProspectStatus.PUCE_ATTRIBUEE,
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.PUCE_ATTRIBUEE: [
        ProspectStatus.EN_ATTENTE_CONFORMITE,  # dev soumet le formulaire d'activation
        ProspectStatus.PUCE_ACTIVEE,            # activation directe (ancienne méthode)
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.EN_ATTENTE_CONFORMITE: [
        ProspectStatus.PUCE_ACTIVEE,     # RC/Admin confirme l'activation
        ProspectStatus.PUCE_ATTRIBUEE,   # RC rejette → retour pour correction
        ProspectStatus.ANNULEE,
    ],
    ProspectStatus.PUCE_ACTIVEE: [],     # état terminal
    ProspectStatus.REFUSEE_RC: [],       # état terminal
    ProspectStatus.ANNULEE: [],          # état terminal
}


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# Notifications (best-effort, n'interrompt jamais le workflow)
# ─────────────────────────────────────────────────────────────────────────────
def _notify(db, **kwargs):
    try:
        from app.services import prospect_notif_service as _n
        return _n.emit(db, **kwargs)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"notif failed: {e}")
        return []


def _ensure_transition(current: ProspectStatus, target: ProspectStatus):
    if target not in ALLOWED_TRANSITIONS.get(current, []):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Transition non autorisée : {current.value} → {target.value}",
        )


def _generate_reference(db: Session) -> str:
    """Génère une référence unique au format PROS-AAAA-NNNNNN.
    Utilise MAX sur les références existantes pour éviter les doublons après suppression."""
    import re
    year = datetime.utcnow().year
    prefix = f"PROS-{year}-"
    # Récupère la référence la plus haute de l'année
    last = db.query(Prospect.reference).filter(
        Prospect.reference.like(f"{prefix}%")
    ).order_by(Prospect.reference.desc()).first()
    if last:
        try:
            last_num = int(re.search(r'(\d+)$', last[0]).group(1))
        except Exception:
            last_num = 0
    else:
        last_num = 0
    # Boucle pour garantir l'unicité même en cas de concurrence
    for attempt in range(20):
        candidate = f"{prefix}{last_num + 1 + attempt:06d}"
        exists = db.query(Prospect.id).filter(Prospect.reference == candidate).first()
        if not exists:
            return candidate
    raise HTTPException(status_code=500, detail="Impossible de générer une référence unique")


def _log_history(
    db: Session,
    prospect: Prospect,
    user: Optional[User],
    decision_type: DecisionType,
    from_status: Optional[ProspectStatus] = None,
    to_status: Optional[ProspectStatus] = None,
    comment: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
    qualification: Optional[str] = None,
):
    entry = ProspectHistory(
        prospect_id=prospect.id,
        user_id=user.id if user else None,
        decision_type=decision_type,
        from_status=from_status,
        to_status=to_status,
        comment=comment,
        extra=extra,
        qualification=qualification,
    )
    db.add(entry)


def _ensure_role(user: User, allowed_roles: List[UserRole], action: str):
    # Normaliser le rôle utilisateur en string lowercase pour comparaison
    user_role_str = str(user.role).lower().replace('userrole.', '')
    allowed_strs = [r.value.lower() if hasattr(r, 'value') else str(r).lower() for r in allowed_roles]
    # Accepter aussi les rôles personnalisés (tout rôle non vide passe si la liste inclut 'admin')
    if user_role_str not in allowed_strs:
        # Les rôles personnalisés (non-standard) ont accès si admin/manager/rc sont dans la liste
        is_custom_role = user_role_str not in [r.value.lower() for r in UserRole]
        admin_like = ['admin', 'manager', 'rc', 'conformite']
        if is_custom_role and any(a in allowed_strs for a in admin_like):
            return  # rôle custom → accès accordé si admin-like est dans les rôles requis
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Rôle insuffisant pour {action} (requis : "
                   f"{', '.join(r.value if hasattr(r, 'value') else str(r) for r in allowed_roles)})",
        )


def _get_user_or_404(db: Session, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Utilisateur {user_id} introuvable",
        )
    return user


def _get_prospect_or_404(db: Session, prospect_id: int) -> Prospect:
    p = db.query(Prospect).filter(Prospect.id == prospect_id).first()
    if not p:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Prospect {prospect_id} introuvable",
        )
    return p


def _ensure_geoloc(prospect: Prospect, override_lat=None, override_lng=None):
    """La géolocalisation est OBLIGATOIRE pour valider une fiche."""
    lat = override_lat if override_lat is not None else prospect.latitude
    lng = override_lng if override_lng is not None else prospect.longitude
    if lat is None or lng is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Géolocalisation obligatoire (latitude/longitude requises) pour valider la fiche.",
        )


# ─────────────────────────────────────────────────────────────────────────────
# CRUD : Création / lecture / mise à jour d'un prospect
# ─────────────────────────────────────────────────────────────────────────────
def create_prospect(db: Session, payload: ProspectCreate, current_user: User) -> Prospect:
    """Soumission initiale par un superviseur ou un développeur."""
    _ensure_role(
        current_user,
        [UserRole.SUPERVISEUR, UserRole.DEVELOPPEUR, UserRole.ADMIN, UserRole.MANAGER, UserRole.RC, UserRole.GESTIONNAIRE, UserRole.COMMERCIAL],
        "soumettre un prospect",
    )

    # Anti-doublon léger : même téléphone principal ouvert
    existing = db.query(Prospect).filter(
        Prospect.telephone_principal == payload.telephone_principal,
        Prospect.status.notin_([
            ProspectStatus.REFUSEE_RC,
            ProspectStatus.ANNULEE,
            ProspectStatus.PUCE_ACTIVEE,
        ])
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Un prospect actif existe déjà avec ce numéro (réf: {existing.reference})."
        )

    now = datetime.utcnow()
    payload_data = payload.model_dump(exclude_unset=True)
    # Convertir les Enum en valeur string pour compatibilité PostgreSQL
    if 'type_local' in payload_data and hasattr(payload_data['type_local'], 'value'):
        payload_data['type_local'] = payload_data['type_local'].value
    if 'frequentation' in payload_data and payload_data['frequentation'] and hasattr(payload_data['frequentation'], 'value'):
        payload_data['frequentation'] = payload_data['frequentation'].value
    if 'piece_identite_type' in payload_data and payload_data['piece_identite_type'] and hasattr(payload_data['piece_identite_type'], 'value'):
        payload_data['piece_identite_type'] = payload_data['piece_identite_type'].value

    prospect = Prospect(
        reference=_generate_reference(db),
        status=ProspectStatus.NOUVELLE,
        submitted_by_id=current_user.id,
        submitted_at=now,
        created_at=now,
        updated_at=now,
        sla_visit_due_at=now + timedelta(hours=SLA_VISIT_HOURS),
        **payload_data,
    )
    db.add(prospect)
    db.flush()

    _log_history(
        db, prospect, current_user,
        decision_type=DecisionType.SUBMIT,
        from_status=None,
        to_status=ProspectStatus.NOUVELLE,
        comment=f"Fiche créée par {str(current_user.role).lower().replace('userrole.', '')}",
    )
    db.commit()
    db.refresh(prospect)

    # 🔔 Notification DB : informer tous les RC qu'une nouvelle demande vient d'être soumise
    try:
        from app.services.notification_service import get_rc_user_ids, create_notif
        rc_ids = get_rc_user_ids(db)
        soumis_par = f"{current_user.prenom or ''} {current_user.nom or ''}".strip()
        role_label = str(current_user.role).lower().replace('userrole.', '').capitalize()
        prospect_nom = f"{prospect.prenom} {prospect.nom}".strip()
        for rc_id in rc_ids:
            create_notif(db,
                user_id=rc_id,
                title=f"🆕 Nouvelle demande — {prospect.reference}",
                message=(
                    f"{role_label} {soumis_par} vient de soumettre une nouvelle demande de puce Orange Money.\n\n"
                    f"Prospect : {prospect.reference} — {prospect_nom}\n"
                    f"Téléphone : {prospect.telephone_principal}\n"
                    f"Quartier : {prospect.quartier or '—'}\n\n"
                    f"Rendez-vous dans Workflow → Étape 2 pour attribuer un développeur pour la visite terrain."
                ),
                prospect_id=prospect.id,
                payload={"etape": 2, "action": "Attribuer un développeur pour la visite (Étape 2)", "prospect_reference": prospect.reference, "prospect_nom": prospect_nom},
            )
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"notif nouvelle demande failed: {e}")

    return prospect


def update_prospect(db: Session, prospect_id: int, payload: ProspectUpdate, current_user: User) -> Prospect:
    """Mise à jour partielle (autorisée tant que la décision RC n'a pas été prise)."""
    p = _get_prospect_or_404(db, prospect_id)
    if p.status in {
        ProspectStatus.APPROUVEE_RC, ProspectStatus.REFUSEE_RC,
        ProspectStatus.PUCE_ATTRIBUEE, ProspectStatus.PUCE_ACTIVEE,
        ProspectStatus.ANNULEE,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Modification interdite à l'état {str(p.status)}",
        )

    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(p, k, v)

    p.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(p)
    return p


def get_prospect(db: Session, prospect_id: int) -> Prospect:
    return _get_prospect_or_404(db, prospect_id)


def list_prospects(
    db: Session,
    current_user: User,
    status_filter: Optional[ProspectStatus] = None,
    assigned_to_me: bool = False,
    submitted_by_me: bool = False,
    search: Optional[str] = None,
    qualification: Optional[str] = None,
    tri: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
) -> List[Prospect]:
    q = db.query(Prospect)

    # Filtrage automatique par rôle :
    # - DEVELOPPEUR : voit ses propres demandes soumises + celles qui lui sont assignées pour visite ou activation
    # - SUPERVISEUR, GESTIONNAIRE : voient uniquement leurs propres demandes soumises
    # - Admin, Manager, RC : voient toutes les demandes
    _role = str(current_user.role).lower().replace('userrole.', '')
    if _role == 'developpeur':
        # Le dev voit : ses propres soumissions + assigné par ID + assigné par nom dans les notes
        nom = (current_user.nom or '').strip()
        prenom = (current_user.prenom or '').strip()
        dev_nom_np = f"{nom} {prenom}".strip()
        dev_nom_pn = f"{prenom} {nom}".strip()
        conditions = [
            Prospect.submitted_by_id == current_user.id,
            Prospect.visit_assigned_to_id == current_user.id,
            Prospect.puce_assigned_to_id == current_user.id,
            Prospect.notes.ilike(f"%{dev_nom_np}%"),
            Prospect.notes.ilike(f"%{dev_nom_pn}%"),
        ]
        if nom and prenom:
            conditions.append(Prospect.notes.ilike(f"%affect%: %{nom}%"))
            conditions.append(Prospect.notes.ilike(f"%affect%: %{prenom}%"))
        q = q.filter(or_(*conditions))
    elif _role in ['superviseur', 'gestionnaire']:
        q = q.filter(Prospect.submitted_by_id == current_user.id)

    if status_filter:
        q = q.filter(Prospect.status == status_filter)

    if assigned_to_me:
        q = q.filter(or_(
            Prospect.visit_assigned_to_id == current_user.id,
            Prospect.puce_assigned_to_id == current_user.id,
        ))
    if submitted_by_me:
        q = q.filter(Prospect.submitted_by_id == current_user.id)

    if search:
        like = f"%{search}%"
        q = q.filter(or_(
            Prospect.reference.ilike(like),
            Prospect.nom.ilike(like),
            Prospect.prenom.ilike(like),
            Prospect.telephone_principal.ilike(like),
            Prospect.quartier.ilike(like),
        ))

    # Filtre par qualité renseignée par le développeur
    if qualification:
        q = q.filter(Prospect.qualification == qualification.strip().upper())

    # Tri : « qualification » = meilleurs d'abord (EXCELLENT → FAIBLE)
    if tri == 'qualification':
        from app.models.prospect import QUALIFICATIONS, QUALIFICATION_RANG
        from sqlalchemy import case
        rang = case(
            {v: QUALIFICATION_RANG[v] for v in QUALIFICATIONS},
            value=Prospect.qualification,
            else_=0,
        )
        return q.order_by(rang.desc(), Prospect.created_at.desc()).offset(skip).limit(limit).all()

    return q.order_by(Prospect.created_at.desc()).offset(skip).limit(limit).all()


# ─────────────────────────────────────────────────────────────────────────────
# WORKFLOW - Étape 1 → 2 : Affectation à un développeur (visite terrain)
# ─────────────────────────────────────────────────────────────────────────────
def assign_visit(db: Session, prospect_id: int, payload: AssignVisitRequest, current_user: User) -> Prospect:
    """
    Affecte (ou réaffecte) un développeur visiteur.
    - États autorisés en entrée : NOUVELLE, REFUSEE_DEV (réaffectation = 2ᵉ opinion)
    - Réservé aux rôles : ADMIN, MANAGER, RC, SUPERVISEUR
    """
    _ensure_role(
        current_user,
        [UserRole.ADMIN, UserRole.MANAGER, UserRole.RC, UserRole.SUPERVISEUR],
        "affecter une visite",
    )
    p = _get_prospect_or_404(db, prospect_id)

    # Support pour les développeurs du réseau (equipe_reseau) via developer_nom
    # ou pour les users avec rôle developpeur via developer_id
    dev_nom = getattr(payload, 'developer_nom', None)
    dev_id = getattr(payload, 'developer_id', None)

    if dev_nom:
        # Développeur du réseau (equipe_reseau) — pas de user ID
        target = None
        target_nom = dev_nom
    elif dev_id:
        target = _get_user_or_404(db, dev_id)
        if str(target.role).lower().replace("userrole.", "") != "developpeur":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="L'utilisateur affecté doit avoir le rôle DEVELOPPEUR.",
            )
        if not target.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Développeur inactif.",
            )
        target_nom = f"{target.nom} {target.prenom or ''}".strip()
    else:
        raise HTTPException(status_code=400, detail="developer_id ou developer_nom requis")

    _ensure_transition(p.status, ProspectStatus.EN_VISITE)
    is_reassignment = (p.status == ProspectStatus.REFUSEE_DEV)

    from_status = p.status
    p.status = ProspectStatus.EN_VISITE
    if target:
        p.visit_assigned_to_id = target.id
    p.visit_assigned_at = datetime.utcnow()
    p.visit_attempts = (p.visit_attempts or 0) + 1
    # Stocker le nom du développeur réseau dans les notes
    if dev_nom:
        existing_notes = p.notes or ""
        p.notes = f"[Développeur affecté: {dev_nom}]\n{existing_notes}".strip()
    # Refresh SLA visite
    p.sla_visit_due_at = datetime.utcnow() + timedelta(hours=SLA_VISIT_HOURS)

    _log_history(
        db, p, current_user,
        decision_type=DecisionType.REASSIGN if is_reassignment else DecisionType.ASSIGN_VISIT,
        from_status=from_status,
        to_status=ProspectStatus.EN_VISITE,
        comment=payload.comment or (f"Réaffectation (tentative #{p.visit_attempts})" if is_reassignment
                                     else f"Visite affectée à {target_nom}"),
        extra={"developer_nom": target_nom, "attempt": p.visit_attempts},
    )
    db.commit()
    db.refresh(p)
    # 🔔 Notif au développeur affecté (seulement si user)
    if target:
        _notify(db, template="visit_assigned", prospect=p, to_user=target)
    # 🔔 Notification DB : informer le développeur (si compte user)
    if target:
        try:
            from app.services.notification_service import notif_visite_assignee
            assigned_by = f"{current_user.nom} {current_user.prenom or ''}".strip()
            notif_visite_assignee(db, developer_id=target.id, prospect_ref=p.reference,
                                  prospect_nom=f"{p.prenom} {p.nom}".strip(),
                                  assigned_by=assigned_by, prospect_id=p.id)
        except Exception:
            pass
    return p


# ─────────────────────────────────────────────────────────────────────────────
# WORKFLOW - Étape 2 : Décision développeur (validation / refus)
# ─────────────────────────────────────────────────────────────────────────────
def dev_decision(db: Session, prospect_id: int, payload: DevDecisionRequest, current_user: User) -> Prospect:
    """
    Le développeur affecté valide ou refuse après visite terrain.
    - Commentaire OBLIGATOIRE
    - Géolocalisation OBLIGATOIRE pour valider
    """
    _ensure_role(current_user, [UserRole.DEVELOPPEUR, UserRole.ADMIN], "décider d'une visite")
    p = _get_prospect_or_404(db, prospect_id)

    if p.status != ProspectStatus.EN_VISITE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Décision impossible : statut courant {str(p.status)}",
        )
    if str(current_user.role).lower().replace("userrole.", "") not in ["admin", "manager"]:
        # Vérifier assignation par ID ou par nom dans les notes
        nom = (current_user.nom or '').strip()
        prenom = (current_user.prenom or '').strip()
        assigned_by_id = p.visit_assigned_to_id == current_user.id
        assigned_by_name = p.notes and (
            f"{prenom} {nom}".upper() in (p.notes or '').upper() or
            f"{nom} {prenom}".upper() in (p.notes or '').upper()
        )
        if not assigned_by_id and not assigned_by_name:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Seul le développeur affecté peut décider de cette visite.",
            )

    # Mise à jour GPS si fournis
    if payload.latitude is not None:
        p.latitude = payload.latitude
    if payload.longitude is not None:
        p.longitude = payload.longitude

    # Un prospect validé par le développeur passe DIRECTEMENT dans la file du RC
    # (étape 4) : c'est le statut EN_ATTENTE_RC qu'attend l'écran de validation RC.
    target_status = ProspectStatus.EN_ATTENTE_RC if payload.approved else ProspectStatus.REFUSEE_DEV
    _ensure_transition(p.status, target_status)

    if payload.approved:
        _ensure_geoloc(p)

    # ── Qualification du prospect (catégorie de qualité) ──
    from app.models.prospect import QUALIFICATIONS, QUALIFICATION_LABELS
    qualif = (payload.qualification or "").strip().upper() or None
    if payload.approved:
        if not qualif:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Veuillez choisir la qualité du prospect (Excellent, Très bon, Bon, Moyen ou Faible).",
            )
        if qualif not in QUALIFICATIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Qualité invalide. Valeurs attendues : " + ", ".join(QUALIFICATION_LABELS.values()),
            )
    else:
        qualif = None

    from_status = p.status
    p.status = target_status
    p.dev_decision_at = datetime.utcnow()
    p.dev_decision_comment = payload.comment
    p.qualification = qualif

    if payload.approved:
        # Démarrage SLA RC
        p.sla_rc_due_at = datetime.utcnow() + timedelta(hours=SLA_RC_DECISION_HOURS)

    _log_history(
        db, p, current_user,
        decision_type=DecisionType.DEV_VALIDATE if payload.approved else DecisionType.DEV_REJECT,
        from_status=from_status,
        to_status=target_status,
        comment=payload.comment,
        qualification=qualif,
    )
    db.commit()
    db.refresh(p)
    # 🔔 Notif au(x) RC quand validé / au superviseur quand refusé
    if payload.approved:
        for rc in db.query(User).filter(User.role.in_(['rc', 'RC', 'conformite', 'CONFORMITE', 'responsable_produit_et_qualit_oprationnelle_']), User.is_active == True).all():
            _notify(db, template="dev_validated", prospect=p, to_user=rc)
    else:
        if p.submitted_by_id:
            sup = db.query(User).get(p.submitted_by_id)
            if sup:
                _notify(db, template="dev_rejected", prospect=p, to_user=sup)
    # 🔔 Notification DB : informer les RC + marquer notifs du dev comme lues
    try:
        from app.services.notification_service import notif_decision_dev, get_rc_user_ids, mark_read_by_type
        rc_ids = get_rc_user_ids(db)
        dev_nom = f"{current_user.nom} {current_user.prenom or ''}".strip()
        notif_decision_dev(db, rc_ids=rc_ids, prospect_ref=p.reference,
                           prospect_nom=f"{p.prenom} {p.nom}".strip(),
                           approved=payload.approved, dev_nom=dev_nom,
                           comment=payload.comment or "", prospect_id=p.id)
        # ✅ Le dev a effectué son action → ses notifs pour ce prospect sont lues
        mark_read_by_type(db, current_user.id, p.id, [])
    except Exception:
        pass
    return p


# ─────────────────────────────────────────────────────────────────────────────
# WORKFLOW - Étape 3 : Décision RC
# ─────────────────────────────────────────────────────────────────────────────
def rc_decision(db: Session, prospect_id: int, payload: RCDecisionRequest, current_user: User) -> Prospect:
    """Décision finale RC : approve / hold / reject."""
    _ensure_role(current_user, [UserRole.RC, UserRole.ADMIN, UserRole.MANAGER], "décision RC")
    p = _get_prospect_or_404(db, prospect_id)

    if p.status not in {ProspectStatus.VALIDEE_DEV, ProspectStatus.EN_ATTENTE_RC}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Décision RC impossible à l'état {p.status.value}",
        )

    mapping = {
        "approve": (ProspectStatus.APPROUVEE_RC, DecisionType.RC_APPROVE),
        "hold":    (ProspectStatus.EN_ATTENTE_RC, DecisionType.RC_HOLD),
        "reject":  (ProspectStatus.REFUSEE_RC,    DecisionType.RC_REJECT),
    }
    target_status, decision_type = mapping[payload.decision]
    _ensure_transition(p.status, target_status)

    from_status = p.status
    p.status = target_status
    p.rc_decision_at = datetime.utcnow()
    p.rc_decision_by_id = current_user.id
    p.rc_decision_comment = payload.comment

    _log_history(
        db, p, current_user,
        decision_type=decision_type,
        from_status=from_status,
        to_status=target_status,
        comment=payload.comment,
    )
    db.commit()
    db.refresh(p)
    # 🔔 Notif WhatsApp/SMS au prospect (approve/reject)
    if target_status == ProspectStatus.APPROUVEE_RC:
        _notify(db, template="rc_approved", prospect=p, to_phone=p.telephone_principal)
    elif target_status == ProspectStatus.REFUSEE_RC:
        _notify(db, template="rc_rejected", prospect=p, to_phone=p.telephone_principal)
    # 🔔 Notification DB : rappel RC pour attribution activation + marquer notifs RC comme lues
    if target_status == ProspectStatus.APPROUVEE_RC:
        try:
            from app.services.notification_service import notif_rc_approuve, get_rc_user_ids, mark_read_by_type
            rc_ids = get_rc_user_ids(db)
            # ✅ RC a agi → marquer ses notifs DECISION_DEV_RECUE comme lues
            mark_read_by_type(db, current_user.id, p.id, [])
            notif_rc_approuve(db, rc_ids=rc_ids, prospect_ref=p.reference,
                              prospect_nom=f"{p.prenom} {p.nom}".strip(), prospect_id=p.id)
        except Exception:
            pass
    return p


# ─────────────────────────────────────────────────────────────────────────────
# WORKFLOW - Étape 4 : Attribution de la puce à un développeur activateur
# ─────────────────────────────────────────────────────────────────────────────
def assign_puce(db: Session, prospect_id: int, payload: PuceAssignRequest, current_user: User) -> Prospect:
    """Le RC attribue une puce et désigne le développeur qui activera."""
    _ensure_role(current_user, [UserRole.RC, UserRole.ADMIN, UserRole.MANAGER], "attribuer une puce")
    p = _get_prospect_or_404(db, prospect_id)
    _ensure_transition(p.status, ProspectStatus.PUCE_ATTRIBUEE)

    activator = _get_user_or_404(db, payload.activator_id)
    if str(activator.role).lower().replace("userrole.", "") != "developpeur":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="L'activateur doit être un DEVELOPPEUR.",
        )

    # Unicité du n° de puce (seulement si renseigné)
    if payload.puce_numero:
        used = db.query(Prospect).filter(
            Prospect.puce_numero == payload.puce_numero,
            Prospect.id != p.id,
        ).first()
        if used:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Numéro de puce déjà utilisé (réf: {used.reference})",
            )

    from_status = p.status
    p.status = ProspectStatus.PUCE_ATTRIBUEE
    p.puce_assigned_to_id = activator.id
    p.puce_assigned_at = datetime.utcnow()
    if payload.puce_numero:
        p.puce_numero = payload.puce_numero
    p.sla_activation_due_at = datetime.utcnow() + timedelta(hours=SLA_ACTIVATION_HOURS)

    _log_history(
        db, p, current_user,
        decision_type=DecisionType.PUCE_ASSIGN,
        from_status=from_status,
        to_status=ProspectStatus.PUCE_ATTRIBUEE,
        comment=payload.comment or f"Développeur {activator.nom} assigné pour activation",
        extra={"puce_numero": payload.puce_numero, "activator_id": activator.id},
    )
    db.commit()
    db.refresh(p)
    # 🔔 Notif au développeur activateur + sortie du stock si présent
    _notify(db, template="puce_assigned", prospect=p, to_user=activator)
    # 🔔 Notification DB : informer le développeur + marquer notifs RC comme lues
    try:
        from app.services.notification_service import notif_activation_assignee, mark_read_by_type
        assigned_by = f"{current_user.nom} {current_user.prenom or ''}".strip()
        # ✅ RC a assigné activation → ses notifs APPROBATION_RC_PENDING sont lues
        mark_read_by_type(db, current_user.id, p.id, [])
        notif_activation_assignee(db, developer_id=activator.id, prospect_ref=p.reference,
                                  prospect_nom=f"{p.prenom} {p.nom}".strip(),
                                  puce_numero=payload.puce_numero or "À renseigner sur le terrain", assigned_by=assigned_by,
                                  prospect_id=p.id)
    except Exception:
        pass
    try:
        from app.services import prospect_stock_service as _stock
        _stock.reserve(db, payload.puce_numero, p.id)
    except HTTPException:
        pass  # Si la puce n'est pas dans le stock géré, on ignore
    except Exception:
        pass
    return p


# ─────────────────────────────────────────────────────────────────────────────
# WORKFLOW - Étape 5 : Activation de la puce + création optionnelle du PDV
# ─────────────────────────────────────────────────────────────────────────────
def activate_puce(db: Session, prospect_id: int, payload: PuceActivateRequest, current_user: User) -> Prospect:
    """Le développeur activateur confirme la pose/activation sur le terrain."""
    activation_roles = {"developpeur", "admin", "manager", "rc", "conformite", "responsable_produit_et_qualit_oprationnelle_"}
    current_role = str(current_user.role).lower().replace("userrole.", "")
    if current_role not in activation_roles:
        raise HTTPException(status_code=403, detail="Rôle non autorisé à finaliser cette activation")
    p = _get_prospect_or_404(db, prospect_id)

    if p.status not in (ProspectStatus.PUCE_ATTRIBUEE, ProspectStatus.EN_ATTENTE_CONFORMITE):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Activation impossible à l'état {p.status.value}",
        )
    reviewer_roles = ["admin", "manager", "rc", "conformite", "responsable_produit_et_qualit_oprationnelle_"]
    if str(current_user.role).lower().replace("userrole.", "") not in reviewer_roles and p.puce_assigned_to_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seul le développeur attribué peut activer cette puce.",
        )

    # La conformité peut finaliser une demande même sans coordonnées GPS.
    # Les coordonnées présentes restent reportées sur le PDV.
    _ensure_transition(p.status, ProspectStatus.PUCE_ACTIVEE)

    from_status = p.status
    p.status = ProspectStatus.PUCE_ACTIVEE
    p.activated_at = datetime.utcnow()

    # Si le dev saisit le numéro de puce dans le formulaire d'activation, on le sauvegarde
    if payload.puce_numero and not p.puce_numero:
        p.puce_numero = payload.puce_numero

    # Mise à jour du PDV existant OU création si introuvable
    # On utilise payload.puce_numero OU p.puce_numero (assigné à l'étape 5 ou maintenant)
    numero_pdv_cible = payload.puce_numero or p.puce_numero
    pdv_id = None
    if payload.create_pdv and numero_pdv_cible:
        p.puce_numero = numero_pdv_cible  # S'assurer que p.puce_numero est bien renseigné
        from app.models.pdv_history import PDVHistory
        from app.models.prospect import ProspectHistory

        # Récupérer le workflow complet du prospect pour l'historique
        prospect_history = db.query(ProspectHistory).filter(
            ProspectHistory.prospect_id == p.id
        ).order_by(ProspectHistory.created_at.asc()).all()

        workflow_steps = []
        for h in prospect_history:
            step_user = f"{h.user.nom} {h.user.prenom or ''}".strip() if h.user else "système"
            workflow_steps.append({
                "decision_type": h.decision_type.value if hasattr(h.decision_type, 'value') else str(h.decision_type),
                "from_status": h.from_status.value if h.from_status and hasattr(h.from_status, 'value') else str(h.from_status or ''),
                "to_status": h.to_status.value if h.to_status and hasattr(h.to_status, 'value') else str(h.to_status or ''),
                "date": h.created_at.isoformat() if h.created_at else None,
                "par": step_user,
                "comment": h.comment or '',
            })

        # Chercher le PDV existant par numéro (trim + insensible à la casse)
        from sqlalchemy import func as sqlfunc
        numero_clean = numero_pdv_cible.strip() if numero_pdv_cible else numero_pdv_cible
        existing_pdv = db.query(PDV).filter(
            sqlfunc.trim(sqlfunc.lower(PDV.numero_pdv)) == sqlfunc.lower(numero_clean)
        ).first()
        # Fallback : cherche aussi par correspondance partielle si toujours pas trouvé
        if not existing_pdv and numero_clean:
            existing_pdv = db.query(PDV).filter(
                PDV.numero_pdv.ilike(f"%{numero_clean}%")
            ).first()
        activated_by = f"{current_user.nom} {current_user.prenom or ''}".strip()

        if existing_pdv:
            # ── Sauvegarder le snapshot ANCIEN gérant dans l'historique ──
            hist = PDVHistory(
                pdv_id=existing_pdv.id,
                numero_pdv=existing_pdv.numero_pdv,
                event_type="ACTIVATION",
                created_by=activated_by,
                prospect_reference=p.reference,
                prospect_id=p.id,
                # Ancien gérant — le champ s'appelle 'nom' dans le modèle PDV
                ancien_nom_gerant=existing_pdv.nom or getattr(existing_pdv, 'nom_gerant', None),
                ancien_telephone=existing_pdv.telephone,
                ancien_superviseur=existing_pdv.superviseur,
                ancien_gestionnaire=existing_pdv.gestionnaire,
                ancien_teleconseillere=existing_pdv.teleconseillere,
                ancien_developpeur=existing_pdv.developpeur,
                ancien_zone=existing_pdv.zone,
                ancien_sous_zone=existing_pdv.sous_zone,
                ancien_quartier=existing_pdv.quartier,
                ancien_adresse=existing_pdv.adresse,
                ancien_statut=existing_pdv.statut.value if existing_pdv.statut else None,
                ancien_type_pdv=existing_pdv.type_pdv.value if existing_pdv.type_pdv else None,
                ancien_date_activation=existing_pdv.date_activation,
                # Nouveau gérant — exactement les valeurs qui seront appliquées au PDV
                nouveau_nom_gerant=payload.nom_gerant or f"{p.prenom} {p.nom}".strip(),
                nouveau_telephone=payload.telephone or p.telephone_principal,
                nouveau_superviseur=payload.superviseur or existing_pdv.superviseur,
                nouveau_gestionnaire=payload.gestionnaire or existing_pdv.gestionnaire,
                nouveau_teleconseillere=payload.teleconseillere or existing_pdv.teleconseillere,
                nouveau_developpeur=payload.developpeur or existing_pdv.developpeur,
                nouveau_zone=payload.zone or existing_pdv.zone,
                nouveau_sous_zone=payload.sous_zone or existing_pdv.sous_zone,
                nouveau_quartier=payload.quartier_pdv or p.quartier or existing_pdv.quartier,
                nouveau_adresse=p.pdv_adresse or p.adresse or existing_pdv.adresse,
                nouveau_type_pdv=getattr(payload, 'type_pdv', None) or (existing_pdv.type_pdv.value if existing_pdv.type_pdv else None),
                # Workflow complet
                workflow_steps=workflow_steps,
                comment=payload.comment or f"Réactivation via prospection {p.reference}",
                extra={"puce_numero": p.puce_numero},
            )
            db.add(hist)

            # ── Mettre à jour le PDV existant avec les nouvelles infos ──
            nom_gerant = payload.nom_gerant or f"{p.prenom} {p.nom}".strip()
            existing_pdv.nom = nom_gerant
            existing_pdv.nom_gerant = nom_gerant
            existing_pdv.telephone = payload.telephone or p.telephone_principal
            existing_pdv.numero_personnel = payload.numero_personnel or existing_pdv.numero_personnel
            existing_pdv.quartier = payload.quartier_pdv or p.quartier or existing_pdv.quartier
            existing_pdv.adresse = payload.adresse or p.pdv_adresse or p.adresse or existing_pdv.adresse
            existing_pdv.latitude = p.latitude or existing_pdv.latitude
            existing_pdv.longitude = p.longitude or existing_pdv.longitude
            existing_pdv.statut = PDVStatut.ACTIF
            existing_pdv.date_activation = datetime.utcnow()
            existing_pdv.gestionnaire = payload.gestionnaire or existing_pdv.gestionnaire
            existing_pdv.superviseur = payload.superviseur or existing_pdv.superviseur
            existing_pdv.teleconseillere = payload.teleconseillere or existing_pdv.teleconseillere
            existing_pdv.developpeur = payload.developpeur or existing_pdv.developpeur
            existing_pdv.zone = payload.zone or existing_pdv.zone
            existing_pdv.sous_zone = payload.sous_zone or existing_pdv.sous_zone
            if payload.type_pdv:
                try:
                    from app.models.pdv import PDVType
                    existing_pdv.type_pdv = PDVType(payload.type_pdv)
                except Exception:
                    pass
            existing_pdv.notes = f"Mis à jour via prospection {p.reference}\n" + (existing_pdv.notes or '')
            existing_pdv.updated_at = datetime.utcnow()
            db.flush()
            p.activated_pdv_id = existing_pdv.id
            pdv_id = existing_pdv.id

        else:
            # ── PDV introuvable → créer un nouveau PDV ──
            nom_gerant = payload.nom_gerant or f"{p.prenom} {p.nom}".strip()
            new_pdv = PDV(
                numero_pdv=p.puce_numero,
                nom=nom_gerant,
                telephone=payload.telephone or p.telephone_principal,
                numero_personnel=payload.numero_personnel,
                quartier=payload.quartier_pdv or p.quartier,
                adresse=payload.adresse or p.pdv_adresse or p.adresse,
                latitude=p.latitude,
                longitude=p.longitude,
                statut=PDVStatut.ACTIF,
                date_activation=datetime.utcnow(),
                nom_gerant=nom_gerant,
                type_pdv=payload.type_pdv or "RS",
                nouvelle_creation=True,
                notes=f"Créé via prospection {p.reference}" + (f"\n{payload.comment}" if payload.comment else ""),
                gestionnaire=payload.gestionnaire,
                superviseur=payload.superviseur,
                teleconseillere=payload.teleconseillere,
                developpeur=payload.developpeur,
                zone=payload.zone,
                sous_zone=payload.sous_zone,
            )
            db.add(new_pdv)
            db.flush()

            # Sauvegarder dans l'historique aussi pour les nouveaux PDVs
            hist = PDVHistory(
                pdv_id=new_pdv.id,
                numero_pdv=new_pdv.numero_pdv,
                event_type="CREATION",
                created_by=activated_by,
                prospect_reference=p.reference,
                prospect_id=p.id,
                nouveau_nom_gerant=f"{p.prenom} {p.nom}".strip(),
                nouveau_telephone=p.telephone_principal,
                nouveau_superviseur=payload.superviseur,
                nouveau_gestionnaire=payload.gestionnaire,
                nouveau_teleconseillere=payload.teleconseillere,
                nouveau_developpeur=activated_by,
                nouveau_zone=payload.zone,
                nouveau_sous_zone=payload.sous_zone,
                nouveau_quartier=payload.quartier_pdv or p.quartier,
                workflow_steps=workflow_steps,
                comment=payload.comment or f"Nouveau PDV créé via prospection {p.reference}",
                extra={"puce_numero": p.puce_numero},
            )
            db.add(hist)
            p.activated_pdv_id = new_pdv.id
            pdv_id = new_pdv.id

    _log_history(
        db, p, current_user,
        decision_type=DecisionType.PUCE_ACTIVATE,
        from_status=from_status,
        to_status=ProspectStatus.PUCE_ACTIVEE,
        comment=payload.comment or "Puce activée sur le terrain",
        extra={"pdv_id": pdv_id, "puce_numero": p.puce_numero},
    )
    db.commit()
    db.refresh(p)
    # 🔔 Notif WhatsApp au prospect + sortie définitive du stock
    _notify(db, template="puce_activated", prospect=p, to_phone=p.telephone_principal)
    # 🔔 Notification DB : informer les RC + marquer notifs du dev comme lues
    try:
        from app.services.notification_service import notif_activation_confirmee, get_rc_user_ids, mark_read_by_type
        rc_ids = get_rc_user_ids(db)
        dev_nom = f"{current_user.nom} {current_user.prenom or ''}".strip()
        # ✅ Dev a activé → ses notifs ACTIVATION_ASSIGNEE sont lues
        mark_read_by_type(db, current_user.id, p.id, [])
        notif_activation_confirmee(db, rc_ids=rc_ids, prospect_ref=p.reference,
                                   prospect_nom=f"{p.prenom} {p.nom}".strip(),
                                   dev_nom=dev_nom, prospect_id=p.id)
    except Exception:
        pass
    try:
        from app.services import prospect_stock_service as _stock
        _stock.mark_activated(db, p.puce_numero)
    except Exception:
        pass
    return p


# ─────────────────────────────────────────────────────────────────────────────
# WORKFLOW - Annulation (à tout moment, sauf états terminaux)
# ─────────────────────────────────────────────────────────────────────────────
def cancel_visit(db: Session, prospect_id: int, motif: str, current_user: User) -> Prospect:
    """
    RC ou Admin annule l'attribution d'une visite terrain.
    Le prospect repasse à NOUVELLE avec le développeur désaffecté.
    """
    _ensure_role(current_user, [UserRole.RC, UserRole.ADMIN], "annuler une visite")
    p = _get_prospect_or_404(db, prospect_id)

    if p.status != ProspectStatus.EN_VISITE:
        raise HTTPException(
            status_code=400,
            detail=f"Impossible d'annuler : le prospect est en état '{p.status.value}', pas 'EN_VISITE'.",
        )

    ancien_dev = p.visit_assigned_to
    from_status = p.status

    # Revenir à NOUVELLE + désaffecter le développeur
    p.status = ProspectStatus.NOUVELLE
    p.visit_assigned_to_id = None
    p.sla_visit_due_at = None

    _log_history(
        db, p, current_user,
        decision_type="ANNULATION_VISITE",
        from_status=from_status,
        to_status=ProspectStatus.NOUVELLE,
        comment=motif or "Annulation de l'attribution de visite par le RC",
    )

    db.commit()
    db.refresh(p)

    # Notifier le développeur désaffecté
    try:
        if ancien_dev:
            _notify(db,
                user_ids=[ancien_dev.id],
                title="⚠️ Visite annulée",
                message=f"La visite du prospect {p.reference} vous a été retirée. Motif: {motif or 'Non précisé'}",
                type="VISITE_ANNULEE",
            )
    except Exception:
        pass

    return p


def cancel_prospect(db: Session, prospect_id: int, payload: CancelRequest, current_user: User) -> Prospect:
    _ensure_role(
        current_user,
        [UserRole.ADMIN, UserRole.MANAGER, UserRole.RC, UserRole.SUPERVISEUR, UserRole.DEVELOPPEUR],
        "annuler un prospect",
    )
    p = _get_prospect_or_404(db, prospect_id)
    if p.status in {ProspectStatus.PUCE_ACTIVEE, ProspectStatus.REFUSEE_RC, ProspectStatus.ANNULEE}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Impossible d'annuler à l'état {p.status.value}",
        )

    from_status = p.status
    p.status = ProspectStatus.ANNULEE

    _log_history(
        db, p, current_user,
        decision_type=DecisionType.CANCEL,
        from_status=from_status,
        to_status=ProspectStatus.ANNULEE,
        comment=payload.comment,
    )
    db.commit()
    db.refresh(p)
    return p


# ─────────────────────────────────────────────────────────────────────────────
# Statistiques globales du module Prospection
# ─────────────────────────────────────────────────────────────────────────────
def get_stats(db: Session, user_id_filter: Optional[int] = None) -> Dict[str, Any]:
    now = datetime.utcnow()

    base_q = db.query(Prospect)
    if user_id_filter:
        base_q = base_q.filter(Prospect.submitted_by_id == user_id_filter)

    total = base_q.with_entities(func.count(Prospect.id)).scalar() or 0

    def cnt(*statuses):
        q = base_q.with_entities(func.count(Prospect.id)).filter(Prospect.status.in_(statuses))
        return q.scalar() or 0

    activees = cnt(ProspectStatus.PUCE_ACTIVEE)
    refusees = cnt(ProspectStatus.REFUSEE_DEV, ProspectStatus.REFUSEE_RC)

    sla_retard = db.query(func.count(Prospect.id)).filter(
        or_(
            (Prospect.sla_visit_due_at < now) & (Prospect.status == ProspectStatus.EN_VISITE),
            (Prospect.sla_rc_due_at < now) & (Prospect.status.in_([
                ProspectStatus.VALIDEE_DEV, ProspectStatus.EN_ATTENTE_RC])),
            (Prospect.sla_activation_due_at < now) & (Prospect.status == ProspectStatus.PUCE_ATTRIBUEE),
        )
    ).scalar() or 0

    # Délai moyen activation (en heures) sur les prospects activés
    delai_moyen = None
    activated = db.query(Prospect).filter(
        Prospect.status == ProspectStatus.PUCE_ACTIVEE,
        Prospect.activated_at.isnot(None),
    ).all()
    if activated:
        deltas = [(p.activated_at - p.submitted_at).total_seconds() / 3600.0 for p in activated]
        delai_moyen = round(sum(deltas) / len(deltas), 1)

    return {
        "total": total,
        "nouvelles": cnt(ProspectStatus.NOUVELLE),
        "en_visite": cnt(ProspectStatus.EN_VISITE),
        "validees_dev": cnt(ProspectStatus.VALIDEE_DEV),
        "en_attente_rc": cnt(ProspectStatus.EN_ATTENTE_RC),
        "approuvees_rc": cnt(ProspectStatus.APPROUVEE_RC),
        "puce_attribuees": cnt(ProspectStatus.PUCE_ATTRIBUEE),
        "activees": activees,
        "refusees": refusees,
        "annulees": cnt(ProspectStatus.ANNULEE),
        "sla_en_retard": sla_retard,
        "taux_activation": round((activees / total) * 100, 1) if total else 0.0,
        "delai_moyen_activation_h": delai_moyen,
    }
