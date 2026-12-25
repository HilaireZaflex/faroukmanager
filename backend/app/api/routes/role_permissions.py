"""API pour la gestion des permissions par rôle et par utilisateur"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import Column, Integer, String, JSON
from app.core.database import Base, get_db
from app.models.user import User, UserRole
from app.api.routes.auth import get_current_user, require_admin

router = APIRouter()

# ── Modèle stockant les permissions par rôle ─────────────────────────────────
class RolePermission(Base):
    __tablename__ = "role_permissions"
    id = Column(Integer, primary_key=True)
    role_id = Column(String, unique=True, nullable=False)
    permissions = Column(JSON, nullable=False, default=dict)
    sidebar_config = Column(JSON, nullable=False, default=dict)

# ── Menus par défaut tous rôles non-admin ─────────────────────────────────────
DEFAULT_MENUS_NON_ADMIN = ["pdvs", "prospection", "evaluations", "alerts"]
DEFAULT_DASHBOARDS_NON_ADMIN = ["omy", "nafama", "kaabu"]
ALL_MENUS = ["pdvs", "prospection", "prospection_energia", "indicateurs", "commissions", "evaluations", "alerts", "reseau", "ia", "carte", "recovery", "import", "reports", "settings", "challenge", "suivi_tc", "reclamations", "missions_appels", "analyse_perf", "formations", "activations", "comptabilite"]
ALL_DASHBOARDS = ["omy", "nafama", "kaabu"]

# ── Missions d'appels : accès réservé à l'encadrement ─────────────────────────
MISSIONS_MENU = "missions_appels"
# Ces rôles peuvent créer / piloter une mission (les TC, elles, la reçoivent).
# `admin` voit tout automatiquement : inutile de le mettre à jour en base.
ROLES_CREATEURS_MISSIONS = [
    "rc",
    "manager",
    "conformite",
    "responsable_produit_et_qualit_oprationnelle_",
]
# Accès minimal accordé au Responsable Conformité, qui n'avait AUCUN menu
MENUS_CONFORMITE = ["pdvs", "prospection", MISSIONS_MENU, "reclamations", "formations", "activations", "comptabilite"]

# ── Analyse Performance : accès réservé à l'encadrement ──────────────────────
ANALYSE_PERF_MENU = "analyse_perf"
ROLES_ANALYSE_PERF = [
    "admin",
    "manager",
    "rc",
    "responsable_produit_et_qualit_oprationnelle_",
]

# ── Permissions sidebar par défaut ──────────────────────────────────────────
DEFAULT_SIDEBAR = {
    "admin": {
        "dashboards": ["omy","nafama","kaabu"],
        "menus": ["pdvs","prospection","indicateurs","commissions","evaluations","alerts","reseau","ia","carte","recovery","import","reports","settings","suivi_tc","reclamations","challenge","missions_appels","analyse_perf","formations","activations","comptabilite"],
    },
    # Tous les autres rôles : menus de base uniquement (+ extras attribués par admin)
    # `suivi_tc` était historiquement réservé à admin/rc/manager (codé en dur côté interface).
    # `reclamations` était visible par TOUS les rôles : il est conservé partout par défaut,
    # puis l'administrateur peut le retirer rôle par rôle.
    "manager":         {"dashboards": DEFAULT_DASHBOARDS_NON_ADMIN, "menus": DEFAULT_MENUS_NON_ADMIN + ["suivi_tc", "reclamations", "challenge", MISSIONS_MENU, ANALYSE_PERF_MENU, "formations", "activations", "comptabilite"]},
    "superviseur":     {"dashboards": DEFAULT_DASHBOARDS_NON_ADMIN, "menus": DEFAULT_MENUS_NON_ADMIN + ["reclamations", "comptabilite"]},
    "gestionnaire":    {"dashboards": DEFAULT_DASHBOARDS_NON_ADMIN, "menus": DEFAULT_MENUS_NON_ADMIN + ["comptabilite"]},
    "rc":              {"dashboards": ALL_DASHBOARDS, "menus": ALL_MENUS},
    "developpeur":     {"dashboards": [], "menus": ["pdvs", "prospection", "reclamations"]},
    "teleconseillere": {"dashboards": [], "menus": ["pdvs", "evaluations", "reclamations"]},
    "commercial":      {"dashboards": [], "menus": ["prospection", "reclamations"]},
    "COMMERCIAL":      {"dashboards": [], "menus": ["prospection", "reclamations"]},
    "conformite":      {"dashboards": DEFAULT_DASHBOARDS_NON_ADMIN, "menus": MENUS_CONFORMITE},
    "responsable_produit_et_qualit_oprationnelle_": {
        "dashboards": DEFAULT_DASHBOARDS_NON_ADMIN,
        "menus": ["pdvs", "prospection", "evaluations", "alerts", "ia", "carte",
                  "recovery", "import", "reports", "reclamations", MISSIONS_MENU,
                  "settings", "suivi_tc", "formations"],
    },
}

# ── Menus additionnels disponibles (que l'admin peut attribuer) ───────────────
EXTRA_MENUS_AVAILABLE = [
    {"id": "missions_appels", "label": "Missions d'appels (encadrement)"},
    {"id": "analyse_perf", "label": "Analyse Performance"},
    {"id": "formations", "label": "Suivi Formation"},
    {"id": "activations", "label": "Suivi des activations"},
    {"id": "prospection_energia", "label": "Prospection ENERGIA"},
    {"id": "suivi_tc",     "label": "Suivi TC (Téléconseillères)"},
    {"id": "reclamations", "label": "Réclamations"},
    {"id": "challenge",    "label": "Orange Awards 2026"},
    {"id": "indicateurs",  "label": "Indicateurs"},
    {"id": "commissions",  "label": "Commissions"},
    {"id": "reseau",       "label": "Gestion Réseau"},
    {"id": "ia",           "label": "Intelligence IA"},
    {"id": "carte",        "label": "Carte"},
    {"id": "recovery",     "label": "Recovery"},
    {"id": "reports",      "label": "Rapports"},
    {"id": "settings",     "label": "Paramètres"},
    {"id": "import",       "label": "Import (admin only)"},
    {"id": "comptabilite", "label": "Comptabilité"},
]


def ensure_missions_menu():
    """Idempotent : donne l'accès « Missions d'appels » aux rôles de l'encadrement.

    Crée au passage la ligne de permissions du Responsable Conformité, qui
    n'existait pas et se retrouvait donc sans AUCUN menu.
    Appelé au démarrage de l'application.
    """
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        for role_id in ROLES_CREATEURS_MISSIONS:
            row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
            if row is None:
                base = DEFAULT_SIDEBAR.get(role_id, {})
                menus = list(base.get("menus") or DEFAULT_MENUS_NON_ADMIN)
                if MISSIONS_MENU not in menus:
                    menus.append(MISSIONS_MENU)
                db.add(RolePermission(
                    role_id=role_id,
                    permissions={},
                    sidebar_config={
                        "dashboards": base.get("dashboards", list(DEFAULT_DASHBOARDS_NON_ADMIN)),
                        "menus": menus,
                    },
                ))
            else:
                cfg = dict(row.sidebar_config or {})
                menus = list(cfg.get("menus") or [])
                if MISSIONS_MENU not in menus:
                    menus.append(MISSIONS_MENU)
                    cfg["menus"] = menus
                    row.sidebar_config = cfg
        db.commit()
        print("✅ Accès « Missions d'appels » vérifié")
    except Exception as e:
        db.rollback()
        print(f"⚠️ Accès « Missions d'appels » non appliqué : {e}")
    finally:
        db.close()


def ensure_analyse_perf_menu():
    """Idempotent : donne l'accès « Analyse Performance » à l'encadrement."""
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        for role_id in ROLES_ANALYSE_PERF:
            row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
            if row is None:
                base = DEFAULT_SIDEBAR.get(role_id, {})
                menus = list(base.get("menus") or DEFAULT_MENUS_NON_ADMIN)
                if ANALYSE_PERF_MENU not in menus:
                    menus.append(ANALYSE_PERF_MENU)
                db.add(RolePermission(
                    role_id=role_id,
                    permissions={},
                    sidebar_config={
                        "dashboards": base.get("dashboards", list(DEFAULT_DASHBOARDS_NON_ADMIN)),
                        "menus": menus,
                    },
                ))
            else:
                cfg = dict(row.sidebar_config or {})
                menus = list(cfg.get("menus") or [])
                if ANALYSE_PERF_MENU not in menus:
                    menus.append(ANALYSE_PERF_MENU)
                    cfg["menus"] = menus
                    row.sidebar_config = cfg
        db.commit()
        print("✅ Accès « Analyse Performance » vérifié")
    except Exception as e:
        db.rollback()
        print(f"⚠️ Accès « Analyse Performance » non appliqué : {e}")
    finally:
        db.close()


# ── Responsable Produit & Qualité Opérationnelle : référentiel + Suivi TC ────
# C'est lui qui met à jour les Zones / Sous-zones / Quartiers (menu Paramètres)
# et qui doit pouvoir lire les commentaires de tous les appels des TC (Suivi TC,
# page en lecture seule pour ce rôle : `peutEditer` reste limité à admin/manager/rc).
RPQO_ROLE = "responsable_produit_et_qualit_oprationnelle_"
RPQO_MENUS_A_AJOUTER = ["settings", "suivi_tc"]


def ensure_rpqo_menus():
    """Idempotent : ouvre « Paramètres » et « Suivi TC » au Responsable Produit & Qualité.

    Aucune permission n'est jamais retirée : on ne fait qu'ajouter les menus manquants.
    Appelé au démarrage de l'application.
    """
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        row = db.query(RolePermission).filter(RolePermission.role_id == RPQO_ROLE).first()
        if row is None:
            base = DEFAULT_SIDEBAR.get(RPQO_ROLE, {})
            menus = list(base.get("menus") or DEFAULT_MENUS_NON_ADMIN)
            for m in RPQO_MENUS_A_AJOUTER:
                if m not in menus:
                    menus.append(m)
            db.add(RolePermission(
                role_id=RPQO_ROLE,
                permissions={},
                sidebar_config={
                    "dashboards": base.get("dashboards", list(DEFAULT_DASHBOARDS_NON_ADMIN)),
                    "menus": menus,
                },
            ))
        else:
            cfg = dict(row.sidebar_config or {})
            menus = list(cfg.get("menus") or [])
            ajoutes = [m for m in RPQO_MENUS_A_AJOUTER if m not in menus]
            if ajoutes:
                menus.extend(ajoutes)
                cfg["menus"] = menus
                row.sidebar_config = cfg
        db.commit()
        print("✅ Accès « Paramètres » et « Suivi TC » vérifiés (Responsable Produit & Qualité)")
    except Exception as e:
        db.rollback()
        print(f"⚠️ Accès Responsable Produit & Qualité non appliqué : {e}")
    finally:
        db.close()


# ── Suivi Formation : encadrement formation (Conformité = chef de file) ─────
FORMATIONS_MENU = "formations"
ROLES_FORMATIONS = [
    "admin",
    "manager",
    "rc",
    "conformite",
    "responsable_produit_et_qualit_oprationnelle_",
]


def ensure_formations_menu():
    """Idempotent : ouvre « Suivi Formation » à l'encadrement formation.

    Le Responsable Conformité est le chef de file : il fait partie du premier
    cercle des rôles autorisés. Aucune permission n'est jamais retirée.
    """
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        for role_id in ROLES_FORMATIONS:
            row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
            if row is None:
                base = DEFAULT_SIDEBAR.get(role_id, {})
                menus = list(base.get("menus") or DEFAULT_MENUS_NON_ADMIN)
                if FORMATIONS_MENU not in menus:
                    menus.append(FORMATIONS_MENU)
                db.add(RolePermission(
                    role_id=role_id,
                    permissions={},
                    sidebar_config={
                        "dashboards": base.get("dashboards", list(DEFAULT_DASHBOARDS_NON_ADMIN)),
                        "menus": menus,
                    },
                ))
            else:
                cfg = dict(row.sidebar_config or {})
                menus = list(cfg.get("menus") or [])
                if FORMATIONS_MENU not in menus:
                    menus.append(FORMATIONS_MENU)
                    cfg["menus"] = menus
                    row.sidebar_config = cfg
        db.commit()
        print("✅ Accès « Suivi Formation » vérifié")
    except Exception as e:
        db.rollback()
        print(f"⚠️ Accès « Suivi Formation » non appliqué : {e}")
    finally:
        db.close()



# ── Suivi des activations (PDV activés via prospection) ─────────────────────
ACTIVATIONS_MENU = "activations"
ROLES_ACTIVATIONS = ["admin", "manager", "rc", "conformite"]


def ensure_activations_menu():
    """Idempotent : ouvre « Suivi des activations » à l'encadrement."""
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        for role_id in ROLES_ACTIVATIONS:
            row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
            if row is None:
                base = DEFAULT_SIDEBAR.get(role_id, {})
                menus = list(base.get("menus") or DEFAULT_MENUS_NON_ADMIN)
                if ACTIVATIONS_MENU not in menus:
                    menus.append(ACTIVATIONS_MENU)
                db.add(RolePermission(role_id=role_id, permissions={},
                                      sidebar_config={"dashboards": base.get("dashboards", list(DEFAULT_DASHBOARDS_NON_ADMIN)),
                                                      "menus": menus}))
            else:
                cfg = dict(row.sidebar_config or {})
                menus = list(cfg.get("menus") or [])
                if ACTIVATIONS_MENU not in menus:
                    menus.append(ACTIVATIONS_MENU)
                    cfg["menus"] = menus
                    row.sidebar_config = cfg
        db.commit()
        print("✅ Accès « Suivi des activations » vérifié")
    except Exception as e:
        db.rollback()
        print(f"⚠️ Accès « Suivi des activations » non appliqué : {e}")
    finally:
        db.close()


# ── Comptabilité : relevés UV (gestionnaires, superviseurs, encadrement) ─────
COMPTABILITE_MENU = "comptabilite"
ROLES_COMPTABILITE = [
    "admin",
    "manager",
    "rc",
    "superviseur",
    "gestionnaire",
    "conformite",
]


def ensure_comptabilite_menu():
    """Idempotent : ouvre « Comptabilité » aux rôles concernés.

    Aucune permission n'est jamais retirée : on ne fait qu'ajouter le menu
    manquant aux lignes de permissions déjà existantes.
    """
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        for role_id in ROLES_COMPTABILITE:
            row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
            if row is None:
                base = DEFAULT_SIDEBAR.get(role_id, {})
                menus = list(base.get("menus") or DEFAULT_MENUS_NON_ADMIN)
                if COMPTABILITE_MENU not in menus:
                    menus.append(COMPTABILITE_MENU)
                db.add(RolePermission(
                    role_id=role_id,
                    permissions={},
                    sidebar_config={
                        "dashboards": base.get("dashboards", list(DEFAULT_DASHBOARDS_NON_ADMIN)),
                        "menus": menus,
                    },
                ))
            else:
                cfg = dict(row.sidebar_config or {})
                menus = list(cfg.get("menus") or [])
                if COMPTABILITE_MENU not in menus:
                    menus.append(COMPTABILITE_MENU)
                    cfg["menus"] = menus
                    row.sidebar_config = cfg
        db.commit()
        print("✅ Accès « Comptabilité » vérifié")
    except Exception as e:
        db.rollback()
        print(f"⚠️ Accès « Comptabilité » non appliqué : {e}")
    finally:
        db.close()


@router.get("/role-permissions")
def get_all_permissions(db: Session = Depends(get_db)):
    """Retourne les permissions sidebar pour tous les rôles"""
    rows = db.query(RolePermission).all()
    result = dict(DEFAULT_SIDEBAR)  # partir des défauts
    for row in rows:
        result[row.role_id] = row.sidebar_config
    return result


@router.get("/role-permissions/{role_id}")
def get_role_permissions(role_id: str, db: Session = Depends(get_db)):
    """Retourne les permissions sidebar pour un rôle spécifique"""
    row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
    if row:
        return row.sidebar_config
    return DEFAULT_SIDEBAR.get(role_id, {"dashboards": [], "menus": []})


@router.post("/role-permissions")
def save_all_permissions(body: dict, db: Session = Depends(get_db)):
    """Sauvegarde les permissions sidebar pour tous les rôles"""
    sidebar_config = body.get("sidebar_config", {})
    permissions = body.get("permissions", {})

    for role_id, config in sidebar_config.items():
        row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
        if row:
            row.sidebar_config = config
            row.permissions = permissions.get(role_id, {})
        else:
            row = RolePermission(
                role_id=role_id,
                sidebar_config=config,
                permissions=permissions.get(role_id, {}),
            )
            db.add(row)

    db.commit()
    return {"success": True, "message": "Permissions sauvegardées avec succès"}


@router.put("/role-permissions/{role_id}")
def update_role_permissions(role_id: str, body: dict, db: Session = Depends(get_db)):
    """Met à jour les permissions d'un rôle spécifique"""
    row = db.query(RolePermission).filter(RolePermission.role_id == role_id).first()
    if row:
        row.sidebar_config = body.get("sidebar_config", row.sidebar_config)
        row.permissions = body.get("permissions", row.permissions)
    else:
        row = RolePermission(
            role_id=role_id,
            sidebar_config=body.get("sidebar_config", {}),
            permissions=body.get("permissions", {}),
        )
        db.add(row)
    db.commit()
    return {"success": True}


@router.post("/role-permissions/reset")
def reset_permissions(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Réinitialise toutes les permissions aux valeurs par défaut (admin only)"""
    db.query(RolePermission).delete()
    db.commit()
    return {"success": True, "message": "Permissions réinitialisées aux valeurs par défaut"}


# ─────────────────────────────────────────────────────────────────────────────
# Permissions par UTILISATEUR (extra menus attribués par l'admin)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/my-permissions")
def get_my_permissions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retourne les permissions complètes de l'utilisateur connecté."""
    role = (current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)).lower()

    # Admin : tout
    if role == "admin":
        return {
            "role": role,
            "menus": DEFAULT_SIDEBAR["admin"]["menus"],
            "dashboards": DEFAULT_SIDEBAR["admin"]["dashboards"],
            "is_admin": True,
        }

    # 1. Lire les permissions du rôle (définies dans Rôles & Permissions)
    role_row = db.query(RolePermission).filter(RolePermission.role_id == role).first()
    if role_row and role_row.sidebar_config:
        base_menus = role_row.sidebar_config.get("menus", list(DEFAULT_MENUS_NON_ADMIN))
        base_dashboards = role_row.sidebar_config.get("dashboards", list(DEFAULT_DASHBOARDS_NON_ADMIN))
    else:
        # Fallback sur les defaults du rôle
        role_defaults = DEFAULT_SIDEBAR.get(role, {})
        base_menus = list(role_defaults.get("menus", DEFAULT_MENUS_NON_ADMIN))
        base_dashboards = list(role_defaults.get("dashboards", DEFAULT_DASHBOARDS_NON_ADMIN))

    # 2. Extras individuels attribués par l'admin (stockés avec role_id = "user_{id}")
    user_key = f"user_{current_user.id}"
    user_row = db.query(RolePermission).filter(RolePermission.role_id == user_key).first()
    extra_menus = []
    if user_row and user_row.sidebar_config:
        extra_menus = user_row.sidebar_config.get("extra_menus", [])
        # Les permissions individuelles remplacent les permissions du rôle si définies
        if "menus" in user_row.sidebar_config:
            base_menus = user_row.sidebar_config.get("menus", base_menus)
        if "dashboards" in user_row.sidebar_config:
            base_dashboards = user_row.sidebar_config.get("dashboards", base_dashboards)

    all_menus = list(set(base_menus + extra_menus))

    return {
        "role": role,
        "menus": all_menus,
        "dashboards": base_dashboards,
        "extra_menus": extra_menus,
        "is_admin": False,
    }


@router.get("/user-permissions/{user_id}")
def get_user_permissions(
    user_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """Retourne les extras attribués à un utilisateur spécifique (admin only)."""
    user_key = f"user_{user_id}"
    row = db.query(RolePermission).filter(RolePermission.role_id == user_key).first()
    extra_menus = row.sidebar_config.get("extra_menus", []) if row else []
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "Utilisateur introuvable")
    return {
        "user_id": user_id,
        "email": user.email,
        "nom": user.nom,
        "role": user.role,
        "extra_menus": extra_menus,
        "available_extra_menus": EXTRA_MENUS_AVAILABLE,
    }


@router.put("/user-permissions/{user_id}")
def set_user_permissions(
    user_id: int,
    body: dict,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """Attribue des menus à un utilisateur (admin only).

    `extra_menus` ajoute des menus à ceux du rôle ; `menus` (facultatif) les
    REMPLACE entièrement, ce qui permet de restreindre un compte à un seul
    module (ex. prospection ENERGIA uniquement).
    """
    extra_menus = body.get("extra_menus")
    menus = body.get("menus")
    dashboards = body.get("dashboards")

    user_key = f"user_{user_id}"
    row = db.query(RolePermission).filter(RolePermission.role_id == user_key).first()
    config = dict(row.sidebar_config or {}) if row else {}

    if extra_menus is not None:
        config["extra_menus"] = extra_menus
    if menus is not None:
        config["menus"] = menus
    if dashboards is not None:
        config["dashboards"] = dashboards

    if row:
        row.sidebar_config = config
    else:
        row = RolePermission(role_id=user_key, sidebar_config=config, permissions={})
        db.add(row)
    db.commit()
    return {"success": True, "user_id": user_id, "sidebar_config": config}


@router.get("/all-users-permissions")
def get_all_users_permissions(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """Liste tous les utilisateurs avec leurs permissions (admin only)."""
    users = db.query(User).filter(User.is_active == True).all()
    result = []
    for u in users:
        user_key = f"user_{u.id}"
        row = db.query(RolePermission).filter(RolePermission.role_id == user_key).first()
        extra_menus = row.sidebar_config.get("extra_menus", []) if row else []
        result.append({
            "id": u.id,
            "email": u.email,
            "nom": u.nom,
            "prenom": u.prenom,
            "role": u.role,
            "extra_menus": extra_menus,
        })
    return {"users": result, "available_extra_menus": EXTRA_MENUS_AVAILABLE}
