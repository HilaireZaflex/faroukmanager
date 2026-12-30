"""Routes API Comptabilité — relevés UV des PDV.

Import de relevés Excel (openpyxl), lignes UV, soldes par PDV et quarantaine
des numéros de PDV inconnus.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
import unicodedata
from datetime import date, date as date_cls, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

import openpyxl
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.api.routes.auth import get_current_user
from app.models.user import User
from app.models.pdv import PDV
from app.models.comptabilite import (
    ComptaAudit,
    ComptaCaisseMouvement,
    ComptaCaisseSoldeInitial,
    ComptaEspece,
    ComptaImport,
    ComptaJournee,
    ComptaLigneUV,
    ComptaNumeroInconnu,
)

router = APIRouter(prefix="/compta", tags=["Comptabilité"])

# Rôles qui voient tout le réseau. Les autres rôles du module sont filtrés.
FULL_ACCESS_ROLES = {"admin", "manager", "rc", "conformite"}
# Rôles autorisés à choisir le gestionnaire concerné lors d'un import.
GESTIONNAIRE_SELECTION_ROLES = {"admin", "manager", "rc"}
SCOPED_ROLES = {"gestionnaire", "superviseur"}
IMPORT_LIMIT = 20000
MAX_ERREURS_RENVOYEES = 200


# ─────────────────────────────────────────────────────────────────────────────
# Périmètre / rôles
# ─────────────────────────────────────────────────────────────────────────────

def _role(user: User) -> str:
    return str(user.role).lower().replace("userrole.", "")


def _user_full_name(user: Optional[User]) -> str:
    if user is None:
        return ""
    if user.prenom and user.prenom.strip():
        return f"{user.prenom} {user.nom}".strip()
    return (user.nom or "").strip()


def _display_user(user: Optional[User]) -> Optional[str]:
    if user is None:
        return None
    nom = f"{user.prenom or ''} {user.nom or ''}".strip()
    return nom or user.email


def _require_scope(user: User) -> str:
    role = _role(user)
    if role not in FULL_ACCESS_ROLES and role not in SCOPED_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Module Comptabilité non autorisé pour ce rôle",
        )
    return role


def _norm_name(value) -> str:
    """Normalise un nom pour comparaison : minuscules, espaces réduits."""
    return " ".join(str(value or "").strip().lower().split())


def _name_variants(name) -> list:
    """Variantes d'un nom complet : « prenom nom » et « nom prenom ».

    Les PDV stockent le superviseur/gestionnaire sous forme de texte libre ; on
    tolère donc les deux ordres pour éviter les ruptures de périmètre.
    """
    base = _norm_name(name)
    if not base:
        return []
    variants = [base]
    parts = base.split()
    if len(parts) > 1:
        rotation = " ".join([parts[-1]] + parts[:-1])
        renverse = " ".join(reversed(parts))
        for v in (rotation, renverse):
            if v not in variants:
                variants.append(v)
    return variants


def _name_eq(column, name: str):
    """Égalité insensible à la casse et aux espaces (noms de gestionnaire/superviseur)."""
    variants = _name_variants(name)
    if not variants:
        return func.lower(func.trim(column)) == ""
    return or_(*[func.lower(func.trim(column)) == v for v in variants])


def _same_name(value: Optional[str], name: Optional[str]) -> bool:
    a = set(_name_variants(value))
    b = set(_name_variants(name))
    return bool(a and b and (a & b))


def _apply_pdv_scope(query, user: User, role: str):
    """Restreint une requête contenant l'entité PDV au périmètre de l'utilisateur."""
    if role == "gestionnaire":
        query = query.filter(_name_eq(PDV.gestionnaire, _user_full_name(user)))
    elif role == "superviseur":
        query = query.filter(_name_eq(PDV.superviseur, _user_full_name(user)))
    return query


def _scope_pdv_ids_select(user: User, role: str):
    if role == "gestionnaire":
        return select(PDV.id).where(_name_eq(PDV.gestionnaire, _user_full_name(user)))
    if role == "superviseur":
        return select(PDV.id).where(_name_eq(PDV.superviseur, _user_full_name(user)))
    return None


def _pdv_in_scope(pdv, user: User, role: str) -> bool:
    if role in FULL_ACCESS_ROLES:
        return True
    if role == "gestionnaire":
        return _same_name(pdv.gestionnaire, _user_full_name(user))
    if role == "superviseur":
        return _same_name(pdv.superviseur, _user_full_name(user))
    return False


def _visible_import_ids_select(user: User, role: str):
    """Sous-requête des imports visibles par l'utilisateur (None = tous)."""
    if role in FULL_ACCESS_ROLES:
        return None
    if role == "gestionnaire":
        # Un gestionnaire voit les imports qui lui sont affectés ou qu'il a créés.
        # Les imports historiques sans gestionnaire (gestionnaire_id IS NULL)
        # restent réservés à l'administrateur.
        return select(ComptaImport.id).where(or_(
            ComptaImport.gestionnaire_id == user.id,
            and_(
                ComptaImport.created_by == user.id,
                ComptaImport.gestionnaire_id.isnot(None),
            ),
        ))
    if role == "superviseur":
        line_imports = (
            select(ComptaLigneUV.import_id)
            .join(PDV, PDV.id == ComptaLigneUV.pdv_id)
            .where(_name_eq(PDV.superviseur, _user_full_name(user)))
        )
        return select(ComptaImport.id).where(or_(
            ComptaImport.created_by == user.id,
            ComptaImport.id.in_(line_imports),
        ))
    # Autres rôles : aucun import visible (déjà bloqués par _require_scope).
    return select(ComptaImport.id).where(ComptaImport.id == -1)


def _apply_import_scope(query, user: User, role: str):
    vis = _visible_import_ids_select(user, role)
    if vis is not None:
        query = query.filter(ComptaImport.id.in_(vis))
    return query


# ─────────────────────────────────────────────────────────────────────────────
# Parsing Excel (tolérant accents / casse / espaces)
# ─────────────────────────────────────────────────────────────────────────────

def _normaliser_texte(value) -> str:
    if value is None:
        return ""
    s = str(value)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _champ_entete(value) -> Optional[str]:
    """Associe un libellé de colonne normalisé à un champ métier."""
    h = _normaliser_texte(value)
    if not h:
        return None
    # Colonnes spécifiques avant les libellés génériques.
    if "partie" in h or "correspondante" in h:
        return "numero_pdv"
    if h in (
        "numero pdv", "num pdv", "no pdv", "n pdv", "numero de pdv",
        "numero du pdv", "compte", "numero compte", "n compte",
        "numero de compte", "pdv", "n pdv",
    ):
        return "numero_pdv"
    if "compte" in h:
        return "numero_pdv"
    if "debit" in h:
        return "envoie"
    if "credit" in h:
        return "retour"
    if "date" in h or "heure" in h:
        return "date_heure"
    if h in (
        "numero", "num", "no", "n", "numero ligne", "num ligne",
        "no ligne", "n ligne", "numero de ligne", "n de ligne",
    ):
        return "numero"
    if h.startswith("numero") or h.startswith("num "):
        return "numero"
    return None


def _mapper_entetes(row) -> dict:
    mapping = {}
    for idx, cell in enumerate(row):
        champ = _champ_entete(cell)
        if champ and champ not in mapping:
            mapping[champ] = idx
    return mapping


def _entete_valide(mapping: dict) -> bool:
    return (
        "date_heure" in mapping
        and "numero_pdv" in mapping
        and ("envoie" in mapping or "retour" in mapping)
    )


def _est_vide(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _lire_feuille(contents: bytes):
    """Lit la feuille active et retourne (mapping entêtes, [(n° ligne, row)])."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(contents), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Fichier Excel illisible. Utilisez un fichier .xlsx valide.",
        )
    try:
        ws = wb.active
        if ws is None:
            ws = wb[wb.sheetnames[0]]
        it = ws.iter_rows(values_only=True)

        mapping = None
        row_no = 0
        # L'entête peut être précédée de quelques lignes de titre.
        for _ in range(30):
            try:
                row = next(it)
            except StopIteration:
                break
            row_no += 1
            m = _mapper_entetes(row)
            if _entete_valide(m):
                mapping = m
                break
        if mapping is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Colonnes introuvables. Colonnes attendues : Numéro, "
                    "Date et Heure, Partie correspondante, Débit, Crédit."
                ),
            )

        data_rows = []
        while True:
            try:
                row = next(it)
            except StopIteration:
                break
            row_no += 1
            if row is None or all(_est_vide(c) for c in row):
                continue
            data_rows.append((row_no, row))
            if len(data_rows) > IMPORT_LIMIT:
                raise HTTPException(
                    status_code=400,
                    detail=f"Le fichier dépasse la limite de {IMPORT_LIMIT} lignes.",
                )
        if not data_rows:
            raise HTTPException(status_code=400, detail="Le fichier ne contient aucune ligne de données.")
        return mapping, data_rows
    finally:
        try:
            wb.close()
        except Exception:
            pass


def _normaliser_numero(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (float, Decimal)):
        try:
            f = float(value)
            if math.isfinite(f) and f.is_integer():
                return str(int(f))
        except Exception:
            pass
        return str(value).strip()
    s = str(value).strip()
    if not s:
        return ""
    s = s.strip("'\" ")
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".", 1)[0]
    return s.strip()


def _parse_datetime(value) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return _excel_serial_to_datetime(float(value))
        except Exception:
            return None
    s = str(value).strip()
    if not s:
        return None
    s = s.replace("\u00a0", " ").replace("\u202f", " ")
    s = s.replace(" à ", " ").replace("T", " ")
    s = re.sub(r"\s+", " ", s)
    # Heures écrites « 12h30 » / « 12 h 30 ».
    s = re.sub(
        r"(\d{1,2})\s*h\s*(\d{2})(?::(\d{2}))?",
        lambda m: f"{m.group(1)}:{m.group(2)}" + (f":{m.group(3)}" if m.group(3) else ""),
        s,
        flags=re.IGNORECASE,
    )
    formats = (
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%d-%m-%Y",
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M",
        "%d.%m.%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
        "%d/%m/%y %H:%M:%S",
        "%d/%m/%y %H:%M",
        "%d/%m/%y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        pass
    if re.fullmatch(r"\d+(\.\d+)?", s):
        try:
            return _excel_serial_to_datetime(float(s))
        except Exception:
            pass
    try:
        from dateutil import parser as date_parser
        dt = date_parser.parse(s, dayfirst=True, fuzzy=False)
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        return None


def _excel_serial_to_datetime(value: float) -> Optional[datetime]:
    if value <= 0 or not math.isfinite(value):
        return None
    from openpyxl.utils.datetime import from_excel
    dt = from_excel(value)
    if isinstance(dt, datetime):
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    if isinstance(dt, date):
        return datetime(dt.year, dt.month, dt.day)
    return None


def _parse_montant(value) -> int:
    """Montant FCFA entier : accepte nombres, espaces, FCFA, virgules/points."""
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ValueError("montant invalide")
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("montant invalide")
        return int(round(value))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("montant invalide")
        return int(value.to_integral_value(rounding=ROUND_HALF_UP))
    s = str(value).strip()
    if not s:
        return 0
    s = s.replace("\u00a0", " ").replace("\u202f", " ").replace(" ", "")
    s = s.upper()
    for token in ("FCFA", "F CFA", "CFA", "XOF"):
        s = s.replace(token, "")
    s = re.sub(r"[^0-9,.\-+]", "", s)
    if not s or s in ("-", "+", ".", ","):
        return 0
    sign = -1 if s.startswith("-") else 1
    s = s.lstrip("+-")
    if not s:
        return 0
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        if re.fullmatch(r"\d{1,3}(,\d{3})+", s):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    elif "." in s:
        # En FCFA, « 1.234.567 » ou « 1.234 » = séparateurs de milliers.
        if re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
            s = s.replace(".", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError("montant invalide")
    return int((d * sign).to_integral_value(rounding=ROUND_HALF_UP))


def _cell(row, mapping: dict, field: str):
    idx = mapping.get(field)
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _parser_lignes(contents: bytes, db: Session, user: User, role: str):
    """Parse le fichier sans écrire en base.

    Retourne (lignes, erreurs, nb_lignes_fichier, mapping).
    """
    mapping, data_rows = _lire_feuille(contents)

    pdvs = db.query(
        PDV.id, PDV.numero_pdv, PDV.nom, PDV.gestionnaire, PDV.superviseur,
    ).all()
    index_pdv = {}
    for p in pdvs:
        key = _normaliser_numero(p.numero_pdv).upper()
        if key:
            index_pdv[key] = p

    parsed = []
    erreurs = []
    for excel_row, row in data_rows:
        item = {
            "ligne_excel": excel_row,
            "numero": None,
            "numero_pdv": "",
            "date_heure": None,
            "envoie": 0,
            "retour": 0,
            "solde_uv": 0,
            "pdv_id": None,
            "pdv_nom": None,
            "inconnu": False,
            "hors_perimetre": False,
            "erreur": None,
            "doublon": False,
        }
        try:
            item["numero"] = _normaliser_numero(_cell(row, mapping, "numero")) or None
            num = _normaliser_numero(_cell(row, mapping, "numero_pdv"))
            if not num:
                raise ValueError("numéro de PDV (Partie correspondante) manquant")
            dt = _parse_datetime(_cell(row, mapping, "date_heure"))
            if dt is None:
                raise ValueError("date/heure invalide ou manquante")
            envoie = _parse_montant(_cell(row, mapping, "envoie"))
            retour = _parse_montant(_cell(row, mapping, "retour"))
        except ValueError as exc:
            message = str(exc) or "ligne invalide"
            item["erreur"] = message
            erreurs.append(f"Ligne {excel_row} : {message}")
            parsed.append(item)
            continue

        item["date_heure"] = dt
        item["envoie"] = int(envoie)
        item["retour"] = int(retour)
        item["solde_uv"] = int(envoie) - int(retour)

        pdv = index_pdv.get(num.upper())
        if pdv is None:
            item["numero_pdv"] = num
            item["inconnu"] = True
        else:
            item["numero_pdv"] = _normaliser_numero(pdv.numero_pdv)
            if not _pdv_in_scope(pdv, user, role):
                item["hors_perimetre"] = True
            else:
                item["pdv_id"] = pdv.id
                item["pdv_nom"] = pdv.nom
        parsed.append(item)

    return parsed, erreurs, len(data_rows), mapping


# ─────────────────────────────────────────────────────────────────────────────
# Doublons / dates / sérialisation
# ─────────────────────────────────────────────────────────────────────────────

def _cle(numero, date_heure, envoie, retour):
    return (
        _normaliser_numero(numero).upper(),
        _naive(date_heure),
        int(envoie or 0),
        int(retour or 0),
    )


def _naive(dt):
    if isinstance(dt, datetime) and dt.tzinfo is not None:
        return dt.replace(tzinfo=None)
    return dt


def _iso(dt):
    if isinstance(dt, (datetime, date)):
        return dt.isoformat()
    return dt


def _existing_keys(db: Session, date_min, date_max, user: User, role: str) -> set:
    """Clés déjà présentes (lignes + quarantaine) sur la période."""
    if date_min is None or date_max is None:
        return set()
    keys = set()

    q = db.query(
        ComptaLigneUV.numero_pdv,
        ComptaLigneUV.date_heure,
        ComptaLigneUV.envoie,
        ComptaLigneUV.retour,
    ).filter(
        ComptaLigneUV.date_heure >= date_min,
        ComptaLigneUV.date_heure <= date_max,
    )
    pdv_scope = _scope_pdv_ids_select(user, role)
    if pdv_scope is not None:
        q = q.filter(ComptaLigneUV.pdv_id.in_(pdv_scope))
    for numero, dt, envoie, retour in q.all():
        keys.add(_cle(numero, dt, envoie, retour))

    uq = db.query(
        ComptaNumeroInconnu.numero,
        ComptaNumeroInconnu.date_heure,
        ComptaNumeroInconnu.envoie,
        ComptaNumeroInconnu.retour,
    ).filter(
        ComptaNumeroInconnu.date_heure >= date_min,
        ComptaNumeroInconnu.date_heure <= date_max,
    )
    vis = _visible_import_ids_select(user, role)
    if vis is not None:
        uq = uq.filter(ComptaNumeroInconnu.import_id.in_(vis))
    for numero, dt, envoie, retour in uq.all():
        keys.add(_cle(numero, dt, envoie, retour))

    return keys


def _parse_query_date(value: Optional[str], end: bool = False):
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    date_only = bool(
        re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw)
        or re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", raw)
    )
    if date_only:
        dt = _parse_datetime(raw)
        if dt is None:
            raise HTTPException(status_code=400, detail=f"Date invalide : {value}")
        if end:
            return dt + timedelta(days=1) - timedelta(microseconds=1)
        return dt
    dt = _parse_datetime(raw)
    if dt is None:
        raise HTTPException(status_code=400, detail=f"Date invalide : {value}")
    return dt


def _item_ligne(ligne: ComptaLigneUV, pdv: Optional[PDV]) -> dict:
    envoie = int(ligne.envoie or 0)
    retour = int(ligne.retour or 0)
    solde = ligne.solde_uv
    if solde is None:
        solde = envoie - retour
    return {
        "id": ligne.id,
        "numero_pdv": ligne.numero_pdv or (pdv.numero_pdv if pdv else None),
        "pdv_nom": pdv.nom if pdv else None,
        "date_heure": _iso(ligne.date_heure),
        "envoie": envoie,
        "retour": retour,
        "solde_uv": int(solde),
        "gestionnaire": pdv.gestionnaire if pdv else None,
        "superviseur": pdv.superviseur if pdv else None,
        "zone": pdv.zone if pdv else None,
        "import_id": ligne.import_id,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Aperçu / confirmation d'import
# ─────────────────────────────────────────────────────────────────────────────

def _valider_gestionnaire_cible(db: Session, gestionnaire_id: int) -> User:
    """Retourne le gestionnaire actif ciblé, ou lève une erreur 400."""
    cible = (
        db.query(User)
        .filter(User.id == gestionnaire_id, User.is_active.is_(True))
        .first()
    )
    if cible is None or _role(cible) != "gestionnaire":
        raise HTTPException(
            status_code=400,
            detail="Gestionnaire introuvable ou inactif",
        )
    return cible


@router.get("/gestionnaires")
def lister_gestionnaires(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Gestionnaires actifs sélectionnables pour un import.

    Admin / manager / rc : tous les gestionnaires actifs.
    Gestionnaire : uniquement lui-même (lecture seule côté interface).
    Autres rôles : refusés (403).
    """
    role = _require_scope(current_user)
    if role in GESTIONNAIRE_SELECTION_ROLES:
        users = [
            u for u in db.query(User).filter(User.is_active.is_(True)).all()
            if _role(u) == "gestionnaire"
        ]
    elif role == "gestionnaire":
        users = [current_user] if current_user.is_active else []
    else:
        raise HTTPException(
            status_code=403,
            detail="Liste des gestionnaires non autorisée pour ce rôle",
        )

    actifs = {u.id for u in users}
    dernieres: dict = {}
    if actifs:
        rows = (
            db.query(
                ComptaImport.gestionnaire_id,
                ComptaImport.created_by,
                ComptaImport.date_import,
            )
            .filter(or_(
                ComptaImport.gestionnaire_id.in_(sorted(actifs)),
                ComptaImport.created_by.in_(sorted(actifs)),
            ))
            .filter(or_(
                ComptaImport.statut.is_(None),
                ComptaImport.statut != "ERREUR",
            ))
            .all()
        )
        for gid, cid, date_import in rows:
            for uid in {gid, cid}:
                if uid in actifs:
                    courante = dernieres.get(uid)
                    if courante is None or (date_import and date_import > courante):
                        dernieres[uid] = date_import

    # Compteur de PDV calculé en une seule lecture (évite une requête par
    # gestionnaire dans la sélection d'import).
    pdv_gestionnaires = [
        nom for (nom,) in (
            db.query(PDV.gestionnaire)
            .filter(PDV.gestionnaire.isnot(None))
            .all()
        )
    ]

    items = []
    for u in users:
        nom_complet = _user_full_name(u) or u.email
        nb_pdv = 0
        if _user_full_name(u):
            nom_u = _user_full_name(u)
            nb_pdv = sum(
                1 for nom_pdv in pdv_gestionnaires
                if _same_name(nom_pdv, nom_u)
            )
        items.append({
            "id": u.id,
            "nom": u.nom,
            "prenom": u.prenom,
            "nom_complet": nom_complet,
            "email": u.email,
            "nb_pdv": nb_pdv,
            "derniere_date_import": _iso(dernieres.get(u.id)),
        })
    items.sort(key=lambda x: (x["nom_complet"] or "").lower())
    return items


@router.post("/import/apercu")
async def apercu_import(
    file: UploadFile = File(...),
    gestionnaire_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analyse un relevé Excel SANS rien écrire en base."""
    role = _require_scope(current_user)

    target_user = None
    if role == "gestionnaire":
        target_user = current_user
    elif role in FULL_ACCESS_ROLES:
        if gestionnaire_id is not None:
            target_user = _valider_gestionnaire_cible(db, gestionnaire_id)
    elif gestionnaire_id is not None:
        raise HTTPException(
            status_code=403,
            detail="Seul l'administrateur peut choisir le gestionnaire de l'import",
        )

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Fichier vide")
    digest = hashlib.sha256(contents).hexdigest()

    parsed, erreurs, nb_lignes, _mapping = _parser_lignes(contents, db, current_user, role)

    # Lignes rattachées à un PDV qui n'appartient pas au gestionnaire choisi.
    nb_hors_gestionnaire = 0
    if target_user is not None:
        nom_cible = _user_full_name(target_user)
        pdv_ids = sorted({
            r["pdv_id"] for r in parsed if r["pdv_id"] is not None
        })
        proprietaires = {}
        if pdv_ids:
            proprietaires = {
                pid: gest for pid, gest in (
                    db.query(PDV.id, PDV.gestionnaire)
                    .filter(PDV.id.in_(pdv_ids))
                    .all()
                )
            }
        for r in parsed:
            if r["erreur"] is not None or r["hors_perimetre"]:
                continue
            if r["pdv_id"] is None:
                continue
            if not _same_name(proprietaires.get(r["pdv_id"]), nom_cible):
                nb_hors_gestionnaire += 1

    dates = [
        r["date_heure"] for r in parsed
        if r["erreur"] is None and r["date_heure"] is not None
    ]
    periode_debut = min(dates) if dates else None
    periode_fin = max(dates) if dates else None
    existing = _existing_keys(db, periode_debut, periode_fin, current_user, role) if dates else set()

    seen = set()
    nb_valides = 0
    nb_doublons = 0
    nb_inconnus = 0
    nb_hors_perimetre = 0
    nb_erreurs = 0

    for r in parsed:
        if r["erreur"] is not None:
            nb_erreurs += 1
            continue
        if r["hors_perimetre"]:
            nb_hors_perimetre += 1
            continue
        key = _cle(r["numero_pdv"], r["date_heure"], r["envoie"], r["retour"])
        if key in existing or key in seen:
            r["doublon"] = True
            nb_doublons += 1
            continue
        seen.add(key)
        if r["inconnu"]:
            nb_inconnus += 1
        else:
            nb_valides += 1

    # 5 exemples (lignes exploitables)
    exemples = []
    for r in parsed:
        if r["erreur"] is not None or r["hors_perimetre"]:
            continue
        statut = "INCONNU" if r["inconnu"] else ("DOUBLON" if r["doublon"] else "OK")
        exemples.append({
            "ligne": r["ligne_excel"],
            "numero": r["numero"],
            "numero_pdv": r["numero_pdv"],
            "pdv_id": r["pdv_id"],
            "pdv_nom": r["pdv_nom"],
            "date_heure": _iso(r["date_heure"]),
            "envoie": r["envoie"],
            "retour": r["retour"],
            "solde_uv": r["solde_uv"],
            "statut": statut,
        })
        if len(exemples) >= 5:
            break

    # Numéros inconnus agrégés par numéro.
    agg = {}
    for r in parsed:
        if r["erreur"] is not None or not r["inconnu"]:
            continue
        numero = r["numero_pdv"]
        a = agg.get(numero)
        if a is None:
            a = {
                "numero": numero,
                "nb_lignes": 0,
                "total_envoie": 0,
                "total_retour": 0,
                "solde_uv": 0,
                "periode_debut": r["date_heure"],
                "periode_fin": r["date_heure"],
                "nb_doublons": 0,
            }
            agg[numero] = a
        a["nb_lignes"] += 1
        a["total_envoie"] += r["envoie"]
        a["total_retour"] += r["retour"]
        a["solde_uv"] += r["solde_uv"]
        if r["date_heure"] < a["periode_debut"]:
            a["periode_debut"] = r["date_heure"]
        if r["date_heure"] > a["periode_fin"]:
            a["periode_fin"] = r["date_heure"]
        if r["doublon"]:
            a["nb_doublons"] += 1

    inconnus = []
    for a in sorted(agg.values(), key=lambda x: (x["numero"] or "")):
        a["periode_debut"] = _iso(a["periode_debut"])
        a["periode_fin"] = _iso(a["periode_fin"])
        inconnus.append(a)

    erreurs_out = erreurs[:MAX_ERREURS_RENVOYEES]
    if len(erreurs) > MAX_ERREURS_RENVOYEES:
        erreurs_out.append(
            f"… {len(erreurs) - MAX_ERREURS_RENVOYEES} autre(s) erreur(s) non affichée(s)"
        )

    existant = (
        db.query(ComptaImport)
        .filter(ComptaImport.hash == digest, ComptaImport.statut != "ERREUR")
        .order_by(ComptaImport.id.desc())
        .first()
    )

    return {
        "fichier": file.filename,
        "hash": digest,
        "nb_lignes": nb_lignes,
        "nb_valides": nb_valides,
        "nb_doublons": nb_doublons,
        "nb_inconnus": nb_inconnus,
        "nb_hors_perimetre": nb_hors_perimetre,
        "nb_hors_gestionnaire": nb_hors_gestionnaire,
        "nb_erreurs": nb_erreurs,
        "periode_debut": _iso(periode_debut),
        "periode_fin": _iso(periode_fin),
        "exemples": exemples,
        "inconnus": inconnus,
        "erreurs": erreurs_out,
        "deja_importe": existant is not None,
        "import_existant_id": existant.id if existant else None,
        "gestionnaire_id": target_user.id if target_user else None,
        "gestionnaire_nom": _display_user(target_user) if target_user else None,
    }


def _supprimer_periode(
    db: Session,
    user: User,
    role: str,
    target_user: Optional[User],
    parsed_valid: list,
    periode_debut: datetime,
    periode_fin: datetime,
) -> int:
    """Mode « remplacer » : efface le relevé existant sur la période/périmètre."""
    q = db.query(ComptaLigneUV).filter(
        ComptaLigneUV.date_heure >= periode_debut,
        ComptaLigneUV.date_heure <= periode_fin,
    )
    if role == "gestionnaire":
        q = q.filter(ComptaLigneUV.pdv_id.in_(
            select(PDV.id).where(_name_eq(PDV.gestionnaire, _user_full_name(user)))
        ))
    elif role == "superviseur":
        q = q.filter(ComptaLigneUV.pdv_id.in_(
            select(PDV.id).where(_name_eq(PDV.superviseur, _user_full_name(user)))
        ))
    elif target_user is not None:
        q = q.filter(ComptaLigneUV.pdv_id.in_(
            select(PDV.id).where(_name_eq(PDV.gestionnaire, _user_full_name(target_user)))
        ))
    else:
        # Admin/manager/rc/conformité sans gestionnaire ciblé : on ne remplace
        # que les PDV présents dans le fichier, pour ne pas effacer le reste du réseau.
        ids = sorted({
            r["pdv_id"] for r in parsed_valid if r["pdv_id"] is not None
        })
        if not ids:
            q = q.filter(ComptaLigneUV.id == -1)
        else:
            q = q.filter(ComptaLigneUV.pdv_id.in_(ids))
    remplacees = q.delete(synchronize_session=False) or 0

    # Quarantaine de la même période (même logique de propriété).
    uq = db.query(ComptaNumeroInconnu).filter(
        ComptaNumeroInconnu.date_heure >= periode_debut,
        ComptaNumeroInconnu.date_heure <= periode_fin,
    )
    vis = _visible_import_ids_select(user, role)
    if vis is not None:
        uq = uq.filter(ComptaNumeroInconnu.import_id.in_(vis))
    elif target_user is not None:
        uq = uq.filter(ComptaNumeroInconnu.import_id.in_(
            select(ComptaImport.id).where(or_(
                ComptaImport.gestionnaire_id == target_user.id,
                ComptaImport.created_by == target_user.id,
            ))
        ))
    else:
        uq = uq.filter(ComptaNumeroInconnu.import_id.in_(
            select(ComptaImport.id).where(ComptaImport.created_by == user.id)
        ))
    uq.delete(synchronize_session=False)
    return int(remplacees)


@router.post("/import/confirmer")
async def confirmer_import(
    file: UploadFile = File(...),
    mode: str = Form("ajouter"),
    gestionnaire_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enregistre l'import : lignes UV, quarantaine, compteurs."""
    role = _require_scope(current_user)
    mode_norm = (mode or "ajouter").strip().lower()
    if mode_norm not in ("ajouter", "remplacer"):
        raise HTTPException(status_code=400, detail="mode doit être 'ajouter' ou 'remplacer'")

    target_user = None
    if role == "gestionnaire":
        # Un gestionnaire importe toujours pour son propre compte.
        target_user = current_user
    elif role in GESTIONNAIRE_SELECTION_ROLES:
        if gestionnaire_id is None:
            raise HTTPException(
                status_code=400,
                detail="Choisissez le gestionnaire concerné",
            )
        target_user = _valider_gestionnaire_cible(db, gestionnaire_id)
    elif role in FULL_ACCESS_ROLES:
        # Conformité : comportement historique conservé (ciblage optionnel).
        if gestionnaire_id is not None:
            target_user = _valider_gestionnaire_cible(db, gestionnaire_id)
    elif gestionnaire_id is not None:
        raise HTTPException(
            status_code=403,
            detail="Seul l'administrateur peut choisir le gestionnaire de l'import",
        )

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Fichier vide")
    digest = hashlib.sha256(contents).hexdigest()

    if mode_norm != "remplacer":
        existant = (
            db.query(ComptaImport)
            .filter(ComptaImport.hash == digest, ComptaImport.statut != "ERREUR")
            .order_by(ComptaImport.id.desc())
            .first()
        )
        if existant is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Ce fichier a déjà été importé. Utilisez le mode « remplacer » pour le réimporter.",
                    "import_id": existant.id,
                    "date_import": _iso(existant.date_import),
                },
            )

    parsed, erreurs, nb_lignes, _mapping = _parser_lignes(contents, db, current_user, role)
    nb_hors_perimetre = sum(
        1 for r in parsed if r["erreur"] is None and r["hors_perimetre"]
    )
    if nb_hors_perimetre:
        raise HTTPException(
            status_code=403,
            detail=(
                f"{nb_hors_perimetre} ligne(s) du fichier concernent des PDV hors de "
                "votre périmètre. Import annulé."
            ),
        )

    valid_rows = [
        r for r in parsed if r["erreur"] is None and not r["hors_perimetre"]
    ]
    if not valid_rows:
        raise HTTPException(status_code=400, detail="Aucune ligne exploitable dans le fichier.")

    dates = [r["date_heure"] for r in valid_rows]
    periode_debut = min(dates)
    periode_fin = max(dates)

    if target_user is not None:
        import_gestionnaire_id = target_user.id
    elif role == "gestionnaire":
        import_gestionnaire_id = current_user.id
    else:
        import_gestionnaire_id = None

    fichier_nom = (file.filename or "releve.xlsx")[:255]
    try:
        nb_remplacees = 0
        if mode_norm == "remplacer":
            nb_remplacees = _supprimer_periode(
                db, current_user, role, target_user, valid_rows,
                periode_debut, periode_fin,
            )

        existing_keys = _existing_keys(db, periode_debut, periode_fin, current_user, role)

        imp = ComptaImport(
            gestionnaire_id=import_gestionnaire_id,
            fichier_nom=fichier_nom,
            hash=digest,
            date_import=datetime.utcnow(),
            periode_debut=periode_debut,
            periode_fin=periode_fin,
            nb_lignes=nb_lignes,
            nb_doublons=0,
            nb_inconnus=0,
            nb_remplacees=nb_remplacees,
            statut="REMPLACE" if mode_norm == "remplacer" else "OK",
            created_by=current_user.id,
        )
        db.add(imp)
        db.flush()

        seen = set()
        nb_valides = 0
        nb_doublons = 0
        nb_inconnus = 0
        nb_erreurs = 0

        for r in parsed:
            if r["erreur"] is not None:
                nb_erreurs += 1
                continue
            if r["hors_perimetre"]:
                continue
            key = _cle(r["numero_pdv"], r["date_heure"], r["envoie"], r["retour"])
            if key in existing_keys or key in seen:
                nb_doublons += 1
                continue
            seen.add(key)
            if r["inconnu"]:
                db.add(ComptaNumeroInconnu(
                    import_id=imp.id,
                    numero=r["numero_pdv"],
                    date_heure=r["date_heure"],
                    envoie=r["envoie"],
                    retour=r["retour"],
                    statut="A_RATTACHER",
                ))
                nb_inconnus += 1
            else:
                db.add(ComptaLigneUV(
                    import_id=imp.id,
                    pdv_id=r["pdv_id"],
                    numero_pdv=r["numero_pdv"],
                    date_heure=r["date_heure"],
                    envoie=r["envoie"],
                    retour=r["retour"],
                    solde_uv=r["solde_uv"],
                ))
                nb_valides += 1

        imp.nb_lignes = nb_lignes
        imp.nb_doublons = nb_doublons
        imp.nb_inconnus = nb_inconnus
        imp.nb_remplacees = nb_remplacees
        db.commit()
        db.refresh(imp)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Erreur lors de l'import : {exc}")

    erreurs_out = erreurs[:MAX_ERREURS_RENVOYEES]
    if len(erreurs) > MAX_ERREURS_RENVOYEES:
        erreurs_out.append(
            f"… {len(erreurs) - MAX_ERREURS_RENVOYEES} autre(s) erreur(s) non affichée(s)"
        )
    return {
        "import_id": imp.id,
        "fichier": imp.fichier_nom,
        "hash": digest,
        "mode": mode_norm,
        "nb_lignes": nb_lignes,
        "nb_valides": nb_valides,
        "nb_inserees": nb_valides,
        "nb_doublons": nb_doublons,
        "nb_inconnus": nb_inconnus,
        "nb_remplacees": nb_remplacees,
        "nb_erreurs": nb_erreurs,
        "nb_hors_perimetre": nb_hors_perimetre,
        "periode_debut": _iso(periode_debut),
        "periode_fin": _iso(periode_fin),
        "statut": imp.statut,
        "gestionnaire_id": imp.gestionnaire_id,
        "gestionnaire_nom": _display_user(target_user) if target_user else None,
        "erreurs": erreurs_out,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Historique des imports
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/imports")
def lister_imports(
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    base = _apply_import_scope(db.query(ComptaImport), current_user, role)
    total = base.count()

    agg_rows = (
        base.with_entities(
            func.coalesce(ComptaImport.gestionnaire_id, ComptaImport.created_by).label("gid"),
            func.max(ComptaImport.date_import).label("derniere"),
        )
        .group_by(func.coalesce(ComptaImport.gestionnaire_id, ComptaImport.created_by))
        .all()
    )

    rows = (
        base.order_by(ComptaImport.date_import.desc(), ComptaImport.id.desc())
        .limit(limit)
        .all()
    )

    user_ids = set()
    for imp in rows:
        if imp.gestionnaire_id is not None:
            user_ids.add(imp.gestionnaire_id)
        if imp.created_by is not None:
            user_ids.add(imp.created_by)
    for gid, _derniere in agg_rows:
        if gid is not None:
            user_ids.add(gid)
    users = {}
    if user_ids:
        users = {
            u.id: u for u in db.query(User).filter(User.id.in_(sorted(user_ids))).all()
        }

    items = []
    for imp in rows:
        gu = users.get(imp.gestionnaire_id or imp.created_by)
        cu = users.get(imp.created_by)
        items.append({
            "id": imp.id,
            "fichier_nom": imp.fichier_nom,
            "hash": imp.hash,
            "date_import": _iso(imp.date_import),
            "periode_debut": _iso(imp.periode_debut),
            "periode_fin": _iso(imp.periode_fin),
            "nb_lignes": int(imp.nb_lignes or 0),
            "nb_doublons": int(imp.nb_doublons or 0),
            "nb_inconnus": int(imp.nb_inconnus or 0),
            "nb_remplacees": int(imp.nb_remplacees or 0),
            "statut": imp.statut,
            "gestionnaire_id": imp.gestionnaire_id,
            "gestionnaire_nom": _display_user(gu),
            "created_by": imp.created_by,
            "created_by_nom": _display_user(cu),
        })

    derniere_par_gestionnaire = {}
    par_gestionnaire = []
    for gid, derniere in agg_rows:
        if derniere is None:
            continue
        cle = str(gid) if gid is not None else "0"
        derniere_par_gestionnaire[cle] = _iso(derniere)
        u = users.get(gid)
        par_gestionnaire.append({
            "gestionnaire_id": gid,
            "gestionnaire_nom": _display_user(u) if u else None,
            "derniere_date_import": _iso(derniere),
        })
    par_gestionnaire.sort(
        key=lambda x: (x["derniere_date_import"] or ""), reverse=True,
    )

    return {
        "count": total,
        "items": items,
        "derniere_date_import": derniere_par_gestionnaire,
        "derniere_date_import_par_gestionnaire": par_gestionnaire,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Lignes UV / dernière transaction
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/lignes")
def lister_lignes(
    gestionnaire: Optional[str] = Query(None),
    superviseur: Optional[str] = Query(None),
    pdv: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    sens: Optional[str] = Query(None),
    depuis: Optional[str] = Query(None),
    jusqu_a: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    query = (
        db.query(ComptaLigneUV, PDV)
        .join(PDV, PDV.id == ComptaLigneUV.pdv_id)
    )
    query = _apply_pdv_scope(query, current_user, role)

    if gestionnaire and gestionnaire.strip():
        query = query.filter(PDV.gestionnaire.ilike(f"%{gestionnaire.strip()}%"))
    if superviseur and superviseur.strip():
        query = query.filter(PDV.superviseur.ilike(f"%{superviseur.strip()}%"))
    if pdv and pdv.strip():
        p = pdv.strip()
        if p.isdigit():
            query = query.filter(or_(PDV.id == int(p), PDV.numero_pdv == p))
        else:
            query = query.filter(or_(
                PDV.numero_pdv.ilike(f"%{p}%"),
                PDV.nom.ilike(f"%{p}%"),
            ))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(
            ComptaLigneUV.numero_pdv.ilike(like),
            PDV.numero_pdv.ilike(like),
            PDV.nom.ilike(like),
        ))
    if sens and sens.strip():
        s = sens.strip().upper()
        if s == "ENVOIE":
            query = query.filter(ComptaLigneUV.envoie > 0)
        elif s == "RETOUR":
            query = query.filter(ComptaLigneUV.retour > 0)
        else:
            raise HTTPException(status_code=400, detail="sens doit être ENVOIE ou RETOUR")

    dt_from = _parse_query_date(depuis, end=False)
    dt_to = _parse_query_date(jusqu_a, end=True)
    if dt_from is not None:
        query = query.filter(ComptaLigneUV.date_heure >= dt_from)
    if dt_to is not None:
        query = query.filter(ComptaLigneUV.date_heure <= dt_to)

    count = query.count()
    rows = (
        query.order_by(ComptaLigneUV.date_heure.desc(), ComptaLigneUV.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    items = [_item_ligne(ligne, pdv_obj) for ligne, pdv_obj in rows]
    return {"count": count, "items": items}


@router.get("/derniere-transaction")
def derniere_transaction(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    query = (
        db.query(ComptaLigneUV, PDV)
        .join(PDV, PDV.id == ComptaLigneUV.pdv_id)
    )
    query = _apply_pdv_scope(query, current_user, role)
    row = (
        query.order_by(ComptaLigneUV.date_heure.desc(), ComptaLigneUV.id.desc())
        .first()
    )
    if row is None:
        return None
    ligne, pdv_obj = row
    importe_par = None
    date_import = None
    fichier = None
    if ligne.import_id:
        imp = db.query(ComptaImport).filter(ComptaImport.id == ligne.import_id).first()
        if imp is not None:
            date_import = _iso(imp.date_import)
            fichier = imp.fichier_nom
            u = db.query(User).filter(User.id == imp.created_by).first()
            if u is not None:
                importe_par = f"{u.prenom or ''} {u.nom or ''}".strip() or u.email
    return {
        "date_heure": _iso(ligne.date_heure),
        "numero_pdv": ligne.numero_pdv or pdv_obj.numero_pdv,
        "pdv_nom": pdv_obj.nom,
        "envoie": int(ligne.envoie or 0),
        "retour": int(ligne.retour or 0),
        "import_id": ligne.import_id,
        "importe_par": importe_par,
        "date_import": date_import,
        "fichier": fichier,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Soldes par PDV / mouvements
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/soldes")
def soldes(
    gestionnaire: Optional[str] = Query(None),
    superviseur: Optional[str] = Query(None),
    etat: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Soldes par PDV du périmètre appelant.

    Filtres optionnels ``gestionnaire`` (nom) et ``superviseur`` (nom) comparés
    au texte stocké sur PDV (insensible à la casse/espaces), et ``etat``
    (``CREANCE`` = solde > 0, ``RELIQUAT`` = solde < 0, ``OK`` = solde = 0,
    ``TOUS`` ou vide = aucun filtre). Le périmètre du rôle reste toujours
    appliqué ; sans paramètre le comportement est inchangé.
    """
    role = _require_scope(current_user)
    nom_gestionnaire, nom_superviseur, _gestionnaire_uid = (
        _resoudre_filtres_dashboard(
            db, current_user, role, gestionnaire, None, superviseur,
        )
    )
    etat_filtre = str(etat or "").strip().upper()
    if etat_filtre in ("", "TOUS", "ALL"):
        etat_filtre = None
    elif etat_filtre not in ("CREANCE", "RELIQUAT", "OK"):
        etat_filtre = None

    agg = (
        db.query(
            ComptaLigneUV.pdv_id.label("pdv_id"),
            func.coalesce(func.sum(ComptaLigneUV.envoie), 0).label("total_envoie"),
            func.coalesce(func.sum(ComptaLigneUV.retour), 0).label("total_retour"),
            func.count(ComptaLigneUV.id).label("nb_lignes"),
            func.max(ComptaLigneUV.date_heure).label("derniere_date_heure"),
        )
        .group_by(ComptaLigneUV.pdv_id)
        .subquery()
    )

    # Opérations espèces VALIDE regroupées par PDV (une seule requête groupée).
    especes_agg = (
        db.query(
            ComptaEspece.pdv_id.label("pdv_id"),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0).label("total_entrees"),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0).label("total_sorties"),
            func.count(ComptaEspece.id).label("nb_operations_especes"),
            func.max(ComptaEspece.date).label("derniere_date_espece"),
        )
        .filter(ComptaEspece.statut == "VALIDE")
        .group_by(ComptaEspece.pdv_id)
        .subquery()
    )

    query = (
        db.query(
            PDV,
            agg.c.total_envoie,
            agg.c.total_retour,
            agg.c.nb_lignes,
            agg.c.derniere_date_heure,
            especes_agg.c.total_entrees,
            especes_agg.c.total_sorties,
            especes_agg.c.nb_operations_especes,
            especes_agg.c.derniere_date_espece,
        )
        .outerjoin(agg, agg.c.pdv_id == PDV.id)
        .outerjoin(especes_agg, especes_agg.c.pdv_id == PDV.id)
    )
    query = _apply_pdv_scope(query, current_user, role)
    query = _apply_dashboard_pdv_filters(
        query, nom_gestionnaire, nom_superviseur,
    )
    rows = query.all()

    now = datetime.utcnow()
    items = []
    for row in rows:
        pdv_obj = row[0]
        total_envoie = int(row[1] or 0)
        total_retour = int(row[2] or 0)
        nb_lignes = int(row[3] or 0)
        derniere_uv = _naive(row[4]) if row[4] is not None else None
        total_entrees = int(row[5] or 0)
        total_sorties = int(row[6] or 0)
        nb_operations_especes = int(row[7] or 0)
        derniere_espece_raw = row[8] if row[8] is not None else None
        derniere_espece = None
        if derniere_espece_raw is not None:
            if isinstance(derniere_espece_raw, datetime):
                derniere_espece = _naive(derniere_espece_raw)
            elif isinstance(derniere_espece_raw, date):
                derniere_espece = datetime(
                    derniere_espece_raw.year,
                    derniere_espece_raw.month,
                    derniere_espece_raw.day,
                )
            else:
                derniere_espece = _parse_datetime(derniere_espece_raw)

        # Dernière activité comptable : dernière ligne UV ou dernière opération espèces.
        candidates = [d for d in (derniere_uv, derniere_espece) if d is not None]
        derniere_activite = max(candidates) if candidates else None

        solde_uv = total_envoie - total_retour
        solde = total_envoie + total_sorties - total_entrees - total_retour
        if solde > 0:
            couleur = "ROUGE"
        elif solde < 0:
            couleur = "VERT"
        else:
            couleur = "GRIS"
        jours_creance = None
        if solde > 0 and derniere_activite is not None:
            jours_creance = max(0, (now - derniere_activite).days)
        items.append({
            "pdv_id": pdv_obj.id,
            "numero_pdv": pdv_obj.numero_pdv,
            "pdv_nom": pdv_obj.nom,
            "zone": pdv_obj.zone,
            "quartier": pdv_obj.quartier,
            "superviseur": pdv_obj.superviseur,
            "gestionnaire": pdv_obj.gestionnaire,
            "total_envoie": total_envoie,
            "total_retour": total_retour,
            "total_entrees": total_entrees,
            "total_sorties": total_sorties,
            "solde": solde,
            "solde_uv": solde_uv,
            "nb_lignes": nb_lignes,
            "nb_operations_especes": nb_operations_especes,
            "derniere_date_heure": _iso(derniere_uv) if derniere_uv is not None else None,
            "derniere_activite": (
                _iso(derniere_activite) if derniere_activite is not None else None
            ),
            "couleur": couleur,
            "jours_creance": jours_creance,
        })

    if etat_filtre == "CREANCE":
        items = [it for it in items if it["solde"] > 0]
    elif etat_filtre == "RELIQUAT":
        items = [it for it in items if it["solde"] < 0]
    elif etat_filtre == "OK":
        items = [it for it in items if it["solde"] == 0]

    items.sort(key=lambda it: (-it["solde"], it["numero_pdv"] or ""))
    return {"count": len(items), "items": items}


@router.get("/pdv/{pdv_id}/mouvements")
def mouvements_pdv(
    pdv_id: int,
    depuis: Optional[str] = Query(None),
    jusqu_a: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    pdv_obj = db.query(PDV).filter(PDV.id == pdv_id).first()
    if pdv_obj is None:
        raise HTTPException(status_code=404, detail="PDV introuvable")
    if not _pdv_in_scope(pdv_obj, current_user, role):
        raise HTTPException(status_code=403, detail="PDV hors de votre périmètre")

    dt_from = _parse_query_date(depuis, end=False)
    dt_to = _parse_query_date(jusqu_a, end=True)
    date_from = dt_from.date() if dt_from is not None else None
    date_to = dt_to.date() if dt_to is not None else None

    uv_base = db.query(ComptaLigneUV).filter(ComptaLigneUV.pdv_id == pdv_obj.id)
    if dt_from is not None:
        uv_base = uv_base.filter(ComptaLigneUV.date_heure >= dt_from)
    if dt_to is not None:
        uv_base = uv_base.filter(ComptaLigneUV.date_heure <= dt_to)

    espece_base = db.query(ComptaEspece).filter(
        ComptaEspece.pdv_id == pdv_obj.id,
        ComptaEspece.statut == "VALIDE",
    )
    if date_from is not None:
        espece_base = espece_base.filter(ComptaEspece.date >= date_from)
    if date_to is not None:
        espece_base = espece_base.filter(ComptaEspece.date <= date_to)

    nb_lignes_uv = uv_base.count()
    nb_operations_especes = espece_base.count()

    totals_uv = uv_base.with_entities(
        func.coalesce(func.sum(ComptaLigneUV.envoie), 0),
        func.coalesce(func.sum(ComptaLigneUV.retour), 0),
        func.max(ComptaLigneUV.date_heure),
    ).first()
    total_envoie = int(totals_uv[0] or 0) if totals_uv else 0
    total_retour = int(totals_uv[1] or 0) if totals_uv else 0
    derniere_uv = (
        _naive(totals_uv[2])
        if totals_uv and totals_uv[2] is not None else None
    )

    totals_espece = espece_base.with_entities(
        func.coalesce(func.sum(case(
            (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
        )), 0),
        func.coalesce(func.sum(case(
            (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
        )), 0),
        func.max(ComptaEspece.date),
    ).first()
    total_entrees = int(totals_espece[0] or 0) if totals_espece else 0
    total_sorties = int(totals_espece[1] or 0) if totals_espece else 0
    derniere_espece = None
    if totals_espece and totals_espece[2] is not None:
        raw_espece = totals_espece[2]
        if isinstance(raw_espece, datetime):
            derniere_espece = _naive(raw_espece)
        elif isinstance(raw_espece, date):
            derniere_espece = datetime(
                raw_espece.year, raw_espece.month, raw_espece.day,
            )
        else:
            derniere_espece = _parse_datetime(raw_espece)

    solde_uv = total_envoie - total_retour
    solde = total_envoie + total_sorties - total_entrees - total_retour
    candidats = [d for d in (derniere_uv, derniere_espece) if d is not None]
    derniere_activite = max(candidats) if candidats else None

    lignes_uv = (
        uv_base.order_by(ComptaLigneUV.date_heure.desc(), ComptaLigneUV.id.desc())
        .limit(500)
        .all()
    )
    especes_rows = (
        db.query(ComptaEspece, User)
        .outerjoin(User, User.id == ComptaEspece.auteur_id)
        .filter(
            ComptaEspece.pdv_id == pdv_obj.id,
            ComptaEspece.statut == "VALIDE",
        )
    )
    if date_from is not None:
        especes_rows = especes_rows.filter(ComptaEspece.date >= date_from)
    if date_to is not None:
        especes_rows = especes_rows.filter(ComptaEspece.date <= date_to)
    especes_rows = (
        especes_rows
        .order_by(
            ComptaEspece.date.desc(),
            ComptaEspece.created_at.desc(),
            ComptaEspece.id.desc(),
        )
        .limit(500)
        .all()
    )

    # Auteur = personne qui a importé le relevé d'origine (affiché dans la colonne Auteur)
    auteurs_import = {}
    import_ids = {l.import_id for l in lignes_uv if l.import_id}
    if import_ids:
        rows_imp = (
            db.query(ComptaImport.id, User)
            .outerjoin(User, User.id == ComptaImport.created_by)
            .filter(ComptaImport.id.in_(import_ids))
            .all()
        )
        for imp_id, u in rows_imp:
            auteurs_import[imp_id] = _display_user(u) if u is not None else None

    items = []
    for ligne in lignes_uv:
        envoie = int(ligne.envoie or 0)
        retour = int(ligne.retour or 0)
        solde_ligne = ligne.solde_uv
        if solde_ligne is None:
            solde_ligne = envoie - retour
        if envoie > 0 and retour == 0:
            sens = "ENVOIE"
        elif retour > 0 and envoie == 0:
            sens = "RETOUR"
        elif envoie >= retour:
            sens = "ENVOIE"
        else:
            sens = "RETOUR"
        item = _item_ligne(ligne, pdv_obj)
        auteur_import = auteurs_import.get(ligne.import_id)
        item.update({
            "type": "UV",
            "categorie": "UV",
            "sens": sens,
            "date": item["date_heure"],
            "auteur": auteur_import,
            "auteur_nom": auteur_import,
        })
        items.append(item)

    for espece, auteur in especes_rows:
        auteur_nom = _display_user(auteur)
        items.append({
            "id": espece.id,
            "type": espece.type,
            "categorie": "ESPECES",
            "sens": espece.type,
            "date": _iso(espece.date),
            "date_heure": _iso(espece.date),
            "montant": int(espece.montant or 0),
            "mode": espece.mode,
            "nom_banque": espece.nom_banque,
            "num_cheque": espece.num_cheque,
            "num_recu": espece.num_recu,
            "auteur": auteur_nom,
            "auteur_nom": auteur_nom,
            "auteur_id": espece.auteur_id,
            "statut": espece.statut,
            "created_at": _iso(espece.created_at),
        })

    def _tri_mouvement(mouvement):
        raw = mouvement.get("date_heure") or mouvement.get("date")
        dt = _parse_datetime(raw) if raw else None
        return dt or datetime.min

    items.sort(key=_tri_mouvement, reverse=True)
    items = items[:500]

    return {
        "pdv_id": pdv_obj.id,
        "numero_pdv": pdv_obj.numero_pdv,
        "numero": pdv_obj.numero_pdv,
        "pdv_nom": pdv_obj.nom,
        "nom": pdv_obj.nom,
        "type": pdv_obj.type_pdv.value if pdv_obj.type_pdv else None,
        "type_pdv": pdv_obj.type_pdv.value if pdv_obj.type_pdv else None,
        "zone": pdv_obj.zone,
        "sous_zone": pdv_obj.sous_zone,
        "quartier": pdv_obj.quartier,
        "superviseur": pdv_obj.superviseur,
        "gestionnaire": pdv_obj.gestionnaire,
        "nom_gerant": pdv_obj.nom_gerant,
        "telephone": pdv_obj.telephone,
        "statut": pdv_obj.statut.value if pdv_obj.statut else None,
        "count": nb_lignes_uv + nb_operations_especes,
        "nb_lignes_uv": nb_lignes_uv,
        "nb_operations_especes": nb_operations_especes,
        "items": items,
        "total_envoie": total_envoie,
        "total_retour": total_retour,
        "total_entrees": total_entrees,
        "total_sorties": total_sorties,
        "solde": solde,
        "solde_uv": solde_uv,
        "derniere_date_heure": _iso(derniere_uv) if derniere_uv is not None else None,
        "derniere_activite": (
            _iso(derniere_activite) if derniere_activite is not None else None
        ),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Numéros inconnus (quarantaine) + rattachement
# ─────────────────────────────────────────────────────────────────────────────

class RattacherInconnuBody(BaseModel):
    pdv_id: int


@router.get("/numeros-inconnus")
def numeros_inconnus(
    statut: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    query = (
        db.query(ComptaNumeroInconnu, PDV, ComptaImport)
        .outerjoin(PDV, PDV.id == ComptaNumeroInconnu.pdv_rattache_id)
        .join(ComptaImport, ComptaImport.id == ComptaNumeroInconnu.import_id)
    )
    vis = _visible_import_ids_select(current_user, role)
    if vis is not None:
        query = query.filter(ComptaNumeroInconnu.import_id.in_(vis))
    if statut and statut.strip():
        query = query.filter(ComptaNumeroInconnu.statut == statut.strip().upper())
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(
            ComptaNumeroInconnu.numero.ilike(like),
            PDV.numero_pdv.ilike(like),
            PDV.nom.ilike(like),
        ))

    count = query.count()
    rows = (
        query.order_by(ComptaNumeroInconnu.date_heure.desc(), ComptaNumeroInconnu.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    items = []
    for inconnu, pdv_rattache, imp in rows:
        envoie = int(inconnu.envoie or 0)
        retour = int(inconnu.retour or 0)
        items.append({
            "id": inconnu.id,
            "import_id": inconnu.import_id,
            "numero": inconnu.numero,
            "date_heure": _iso(inconnu.date_heure),
            "envoie": envoie,
            "retour": retour,
            "solde_uv": envoie - retour,
            "statut": inconnu.statut,
            "pdv_rattache_id": inconnu.pdv_rattache_id,
            "pdv_rattache_numero": pdv_rattache.numero_pdv if pdv_rattache else None,
            "pdv_rattache_nom": pdv_rattache.nom if pdv_rattache else None,
            "created_at": _iso(inconnu.created_at),
            "fichier_nom": imp.fichier_nom if imp else None,
            "gestionnaire_id": imp.gestionnaire_id if imp else None,
        })
    return {"count": count, "items": items}


@router.post("/numeros-inconnus/{inconnu_id}/rattacher")
def rattacher_numero(
    inconnu_id: int,
    body: RattacherInconnuBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rattache un numéro inconnu (et ses lignes sœurs) à un PDV existant."""
    role = _require_scope(current_user)
    inconnu = (
        db.query(ComptaNumeroInconnu)
        .filter(ComptaNumeroInconnu.id == inconnu_id)
        .first()
    )
    if inconnu is None:
        raise HTTPException(status_code=404, detail="Numéro inconnu introuvable")

    vis = _visible_import_ids_select(current_user, role)
    if vis is not None:
        visible = (
            db.query(ComptaImport.id)
            .filter(ComptaImport.id == inconnu.import_id, ComptaImport.id.in_(vis))
            .first()
        )
        if visible is None:
            raise HTTPException(status_code=403, detail="Numéro inconnu hors de votre périmètre")

    pdv_obj = db.query(PDV).filter(PDV.id == body.pdv_id).first()
    if pdv_obj is None:
        raise HTTPException(status_code=404, detail="PDV introuvable")
    if not _pdv_in_scope(pdv_obj, current_user, role):
        raise HTTPException(status_code=403, detail="PDV hors de votre périmètre")
    if inconnu.statut == "RATTACHE":
        raise HTTPException(status_code=409, detail="Ce numéro est déjà rattaché")

    # Toutes les lignes en quarantaine du même numéro (visibles) suivent.
    query = db.query(ComptaNumeroInconnu).filter(
        ComptaNumeroInconnu.numero == inconnu.numero,
        ComptaNumeroInconnu.statut == "A_RATTACHER",
    )
    if vis is not None:
        query = query.filter(ComptaNumeroInconnu.import_id.in_(vis))
    rows = query.all()
    if inconnu.id not in {r.id for r in rows}:
        rows.append(inconnu)

    nb_lignes_creees = 0
    try:
        for r in rows:
            if r.date_heure is None:
                continue
            deja = (
                db.query(ComptaLigneUV.id)
                .filter(
                    ComptaLigneUV.pdv_id == pdv_obj.id,
                    ComptaLigneUV.date_heure == r.date_heure,
                    ComptaLigneUV.envoie == int(r.envoie or 0),
                    ComptaLigneUV.retour == int(r.retour or 0),
                )
                .first()
            )
            if deja is None:
                envoie = int(r.envoie or 0)
                retour = int(r.retour or 0)
                db.add(ComptaLigneUV(
                    import_id=r.import_id,
                    pdv_id=pdv_obj.id,
                    numero_pdv=pdv_obj.numero_pdv,
                    date_heure=r.date_heure,
                    envoie=envoie,
                    retour=retour,
                    solde_uv=envoie - retour,
                ))
                nb_lignes_creees += 1
            r.statut = "RATTACHE"
            r.pdv_rattache_id = pdv_obj.id
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Rattachement impossible : {exc}")

    return {
        "success": True,
        "id": inconnu.id,
        "numero": inconnu.numero,
        "pdv_id": pdv_obj.id,
        "pdv_numero": pdv_obj.numero_pdv,
        "pdv_nom": pdv_obj.nom,
        "statut": "RATTACHE",
        "nb_numeros_rattaches": len(rows),
        "nb_lignes_rattachees": nb_lignes_creees,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Lot 2 — Opérations espèces (rentrées / sorties) + audit
# ─────────────────────────────────────────────────────────────────────────────

ESPECE_TYPES = ("RENTREE", "SORTIE")
ESPECE_MODES = ("ESPECES", "BANQUE", "CHEQUE")
ESPECE_STATUTS = ("BROUILLON", "VALIDE", "ANNULEE", "APPROUVEE")
ESPECE_AUDIT_TABLE = "compta_especes"
ESPECE_DELAI_JOURS = 7


def _parse_date_operation(value) -> date_cls:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise HTTPException(status_code=400, detail="date manquante")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date_cls):
        return value
    dt = _parse_query_date(str(value), end=False)
    if dt is None:
        raise HTTPException(status_code=400, detail="date invalide")
    return dt.date()


def _valider_champs_espece(type_, montant, mode, nom_banque, num_cheque, num_recu) -> dict:
    """Valide et normalise les champs métier d'une opération espèces."""
    type_norm = str(type_ or "").strip().upper()
    if type_norm not in ESPECE_TYPES:
        raise HTTPException(
            status_code=400,
            detail="type invalide : RENTREE ou SORTIE attendu",
        )
    mode_norm = str(mode or "").strip().upper()
    if mode_norm not in ESPECE_MODES:
        raise HTTPException(
            status_code=400,
            detail="mode invalide : ESPECES, BANQUE ou CHEQUE attendu",
        )
    if isinstance(montant, bool) or montant is None:
        raise HTTPException(status_code=400, detail="montant invalide")
    try:
        montant_int = int(montant)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="montant invalide")
    if isinstance(montant, float) and not montant.is_integer():
        raise HTTPException(status_code=400, detail="Le montant doit être un entier (FCFA)")
    if montant_int <= 0:
        raise HTTPException(
            status_code=400,
            detail="Le montant doit être supérieur à 0",
        )

    nom_banque_norm = (
        str(nom_banque).strip()[:120]
        if nom_banque is not None and str(nom_banque).strip()
        else None
    )
    num_cheque_norm = (
        str(num_cheque).strip()[:60]
        if num_cheque is not None and str(num_cheque).strip()
        else None
    )
    num_recu_norm = (
        str(num_recu).strip()[:60]
        if num_recu is not None and str(num_recu).strip()
        else None
    )

    if mode_norm == "BANQUE":
        if not nom_banque_norm:
            raise HTTPException(
                status_code=400,
                detail="Nom de banque obligatoire pour un paiement par banque",
            )
        num_cheque_norm = None
    elif mode_norm == "CHEQUE":
        if not num_cheque_norm:
            raise HTTPException(
                status_code=400,
                detail="Numéro de chèque obligatoire pour un paiement par chèque",
            )
        nom_banque_norm = None
    else:
        nom_banque_norm = None
        num_cheque_norm = None

    return {
        "type": type_norm,
        "montant": montant_int,
        "mode": mode_norm,
        "nom_banque": nom_banque_norm,
        "num_cheque": num_cheque_norm,
        "num_recu": num_recu_norm,
    }


def _espece_snapshot(espece: ComptaEspece) -> dict:
    """Instantané JSON-sérialisable pour le journal d'audit."""
    return {
        "id": espece.id,
        "pdv_id": espece.pdv_id,
        "date": _iso(espece.date),
        "type": espece.type,
        "montant": int(espece.montant or 0),
        "mode": espece.mode,
        "nom_banque": espece.nom_banque,
        "num_cheque": espece.num_cheque,
        "num_recu": espece.num_recu,
        "auteur_id": espece.auteur_id,
        "statut": espece.statut,
        "motif": espece.motif,
        "modifiable_jusqu_a": _iso(espece.modifiable_jusqu_a),
        "created_at": _iso(espece.created_at),
        "updated_at": _iso(espece.updated_at),
    }


def _espece_item(espece: ComptaEspece, pdv: Optional[PDV], auteur: Optional[User], now=None) -> dict:
    now = now or datetime.utcnow()
    until = _naive(espece.modifiable_jusqu_a)
    reste_secondes = (until - now).total_seconds() if until is not None else 0
    encore_jours = int(math.ceil(reste_secondes / 86400.0)) if reste_secondes > 0 else 0
    modifiable = bool(
        espece.statut not in ("ANNULEE", "APPROUVEE")
        and until is not None
        and now <= until
    )
    item = _espece_snapshot(espece)
    item.update({
        "pdv_id": pdv.id if pdv is not None else espece.pdv_id,
        "pdv_numero": pdv.numero_pdv if pdv is not None else None,
        "pdv_nom": pdv.nom if pdv is not None else None,
        "zone": pdv.zone if pdv is not None else None,
        "superviseur": pdv.superviseur if pdv is not None else None,
        "gestionnaire": pdv.gestionnaire if pdv is not None else None,
        "auteur_nom": _display_user(auteur),
        "modifiable_encore_jours": encore_jours,
        "modifiable": modifiable,
    })
    return item


def _ajouter_audit(
    db: Session,
    espece: ComptaEspece,
    action: str,
    auteur_id: Optional[int],
    ancienne,
    nouvelle,
) -> None:
    db.add(ComptaAudit(
        table_nom=ESPECE_AUDIT_TABLE,
        enregistrement_id=espece.id,
        action=action,
        ancienne_valeur=ancienne,
        nouvelle_valeur=nouvelle,
        auteur_id=auteur_id,
        created_at=datetime.utcnow(),
    ))


def _get_pdv_autorise(db: Session, pdv_id: int, user: User, role: str) -> PDV:
    pdv = db.query(PDV).filter(PDV.id == pdv_id).first()
    if pdv is None:
        raise HTTPException(status_code=404, detail="PDV introuvable")
    if not _pdv_in_scope(pdv, user, role):
        raise HTTPException(status_code=403, detail="PDV hors de votre périmètre")
    return pdv


def _charger_espece_autorisee(
    db: Session, espece_id: int, user: User, role: str,
):
    espece = db.query(ComptaEspece).filter(ComptaEspece.id == espece_id).first()
    if espece is None:
        raise HTTPException(status_code=404, detail="Opération introuvable")
    pdv = db.query(PDV).filter(PDV.id == espece.pdv_id).first()
    if pdv is None:
        raise HTTPException(status_code=404, detail="PDV introuvable")
    if not _pdv_in_scope(pdv, user, role):
        raise HTTPException(status_code=403, detail="Opération hors de votre périmètre")
    return espece, pdv


class EspeceCreateBody(BaseModel):
    pdv_id: int
    date: str
    type: str
    montant: int
    mode: str
    nom_banque: Optional[str] = None
    num_cheque: Optional[str] = None
    num_recu: Optional[str] = None


class EspeceUpdateBody(BaseModel):
    pdv_id: Optional[int] = None
    date: Optional[str] = None
    type: Optional[str] = None
    montant: Optional[int] = None
    mode: Optional[str] = None
    nom_banque: Optional[str] = None
    num_cheque: Optional[str] = None
    num_recu: Optional[str] = None


@router.post("/especes")
def creer_espece(
    body: EspeceCreateBody,
    motif: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Crée une opération espèces en BROUILLON (aperçu confirmé côté UI)."""
    role = _require_scope(current_user)
    pdv = _get_pdv_autorise(db, body.pdv_id, current_user, role)
    date_op = _parse_date_operation(body.date)
    override = _verifier_journee_verrouillee(
        db, pdv, date_op, current_user, role, motif,
    )
    champs = _valider_champs_espece(
        body.type, body.montant, body.mode,
        body.nom_banque, body.num_cheque, body.num_recu,
    )
    now = datetime.utcnow()
    espece = ComptaEspece(
        pdv_id=pdv.id,
        date=date_op,
        auteur_id=current_user.id,
        statut="BROUILLON",
        modifiable_jusqu_a=now + timedelta(days=ESPECE_DELAI_JOURS),
        created_at=now,
        updated_at=now,
        **champs,
    )
    try:
        db.add(espece)
        db.flush()
        _ajouter_audit(
            db, espece, "CREATE", current_user.id, None, _espece_snapshot(espece),
        )
        _auditer_override_journee(
            db, override, espece.id, "CREATE", current_user, now,
        )
        db.commit()
        db.refresh(espece)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Création impossible : {exc}")
    return _espece_item(espece, pdv, current_user)


@router.post("/especes/{espece_id}/valider")
def valider_espece(
    espece_id: int,
    motif: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    espece, pdv = _charger_espece_autorisee(db, espece_id, current_user, role)
    override = _verifier_journee_verrouillee(
        db, pdv, espece.date, current_user, role, motif,
    )
    if (
        espece.auteur_id != current_user.id
        and role not in FULL_ACCESS_ROLES
        and role != "gestionnaire"
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Validation réservée à l'auteur, à un gestionnaire ou à un "
                "administrateur du périmètre"
            ),
        )
    if espece.statut != "BROUILLON":
        raise HTTPException(
            status_code=409,
            detail=f"Cette opération est déjà {espece.statut.lower()} : validation impossible",
        )
    now = datetime.utcnow()
    ancienne = _espece_snapshot(espece)
    try:
        espece.statut = "VALIDE"
        espece.updated_at = now
        db.flush()
        _ajouter_audit(
            db, espece, "VALIDATE", current_user.id, ancienne, _espece_snapshot(espece),
        )
        _auditer_override_journee(
            db, override, espece.id, "VALIDATE", current_user, now,
        )
        db.commit()
        db.refresh(espece)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Validation impossible : {exc}")
    auteur = db.query(User).filter(User.id == espece.auteur_id).first()
    return _espece_item(espece, pdv, auteur)


@router.patch("/especes/{espece_id}")
def modifier_espece(
    espece_id: int,
    body: EspeceUpdateBody,
    motif: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    espece, pdv = _charger_espece_autorisee(db, espece_id, current_user, role)
    override_old = _verifier_journee_verrouillee(
        db, pdv, espece.date, current_user, role, motif,
    )
    now = datetime.utcnow()
    if now > _naive(espece.modifiable_jusqu_a):
        raise HTTPException(status_code=403, detail="Modification impossible après 7 jours")
    if espece.statut in ("ANNULEE", "APPROUVEE"):
        raise HTTPException(
            status_code=403,
            detail="Opération verrouillée : modification impossible",
        )

    provided = body.model_dump(exclude_unset=True)
    if not provided:
        raise HTTPException(status_code=400, detail="Aucune modification fournie")

    new_pdv = pdv
    if "pdv_id" in provided and provided["pdv_id"] is not None:
        if provided["pdv_id"] != espece.pdv_id:
            new_pdv = _get_pdv_autorise(db, int(provided["pdv_id"]), current_user, role)
    new_date = (
        _parse_date_operation(provided["date"])
        if "date" in provided else espece.date
    )
    override_new = None
    if new_pdv.id != pdv.id or new_date != espece.date:
        override_new = _verifier_journee_verrouillee(
            db, new_pdv, new_date, current_user, role, motif,
        )
    raw_type = provided["type"] if "type" in provided else espece.type
    raw_montant = provided["montant"] if "montant" in provided else espece.montant
    raw_mode = provided["mode"] if "mode" in provided else espece.mode
    raw_nom_banque = (
        provided["nom_banque"] if "nom_banque" in provided else espece.nom_banque
    )
    raw_num_cheque = (
        provided["num_cheque"] if "num_cheque" in provided else espece.num_cheque
    )
    raw_num_recu = (
        provided["num_recu"] if "num_recu" in provided else espece.num_recu
    )
    champs = _valider_champs_espece(
        raw_type, raw_montant, raw_mode, raw_nom_banque, raw_num_cheque, raw_num_recu,
    )

    ancienne = _espece_snapshot(espece)
    try:
        espece.pdv_id = new_pdv.id
        espece.date = new_date
        espece.type = champs["type"]
        espece.montant = champs["montant"]
        espece.mode = champs["mode"]
        espece.nom_banque = champs["nom_banque"]
        espece.num_cheque = champs["num_cheque"]
        espece.num_recu = champs["num_recu"]
        espece.updated_at = now
        db.flush()
        _ajouter_audit(
            db, espece, "UPDATE", current_user.id, ancienne, _espece_snapshot(espece),
        )
        _auditer_override_journee(
            db, override_old, espece.id, "UPDATE", current_user, now,
        )
        if override_new is not None and (
            override_old is None
            or override_new["journee"].id != override_old["journee"].id
        ):
            _auditer_override_journee(
                db, override_new, espece.id, "UPDATE", current_user, now,
            )
        db.commit()
        db.refresh(espece)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Modification impossible : {exc}")
    auteur = db.query(User).filter(User.id == espece.auteur_id).first()
    return _espece_item(espece, new_pdv, auteur)


@router.delete("/especes/{espece_id}")
def annuler_espece(
    espece_id: int,
    motif: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Annule logiquement l'opération (statut ANNULEE, aucune suppression physique)."""
    role = _require_scope(current_user)
    espece, pdv = _charger_espece_autorisee(db, espece_id, current_user, role)
    override = _verifier_journee_verrouillee(
        db, pdv, espece.date, current_user, role, motif,
    )
    now = datetime.utcnow()
    if now > _naive(espece.modifiable_jusqu_a):
        raise HTTPException(status_code=403, detail="Suppression impossible après 7 jours")
    if espece.statut in ("ANNULEE", "APPROUVEE"):
        raise HTTPException(
            status_code=403,
            detail="Opération verrouillée : suppression impossible",
        )
    ancienne = _espece_snapshot(espece)
    try:
        espece.statut = "ANNULEE"
        espece.updated_at = now
        db.flush()
        _ajouter_audit(
            db, espece, "CANCEL", current_user.id, ancienne, _espece_snapshot(espece),
        )
        _auditer_override_journee(
            db, override, espece.id, "CANCEL", current_user, now,
        )
        db.commit()
        db.refresh(espece)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Annulation impossible : {exc}")
    auteur = db.query(User).filter(User.id == espece.auteur_id).first()
    return _espece_item(espece, pdv, auteur)


@router.get("/especes")
def lister_especes(
    gestionnaire: Optional[str] = Query(None),
    superviseur: Optional[str] = Query(None),
    pdv: Optional[str] = Query(None),
    type: Optional[str] = Query(None),
    mode: Optional[str] = Query(None),
    statut: Optional[str] = Query(None),
    depuis: Optional[str] = Query(None),
    jusqu_a: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    query = (
        db.query(ComptaEspece, PDV, User)
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .outerjoin(User, User.id == ComptaEspece.auteur_id)
    )
    query = _apply_pdv_scope(query, current_user, role)

    if gestionnaire and gestionnaire.strip():
        query = query.filter(PDV.gestionnaire.ilike(f"%{gestionnaire.strip()}%"))
    if superviseur and superviseur.strip():
        query = query.filter(PDV.superviseur.ilike(f"%{superviseur.strip()}%"))
    if pdv and pdv.strip():
        p = pdv.strip()
        if p.isdigit():
            query = query.filter(or_(
                PDV.id == int(p),
                PDV.numero_pdv.ilike(f"%{p}%"),
            ))
        else:
            query = query.filter(or_(
                PDV.numero_pdv.ilike(f"%{p}%"),
                PDV.nom.ilike(f"%{p}%"),
            ))
    if type and type.strip():
        t = type.strip().upper()
        if t not in ESPECE_TYPES:
            raise HTTPException(status_code=400, detail="type invalide : RENTREE ou SORTIE attendu")
        query = query.filter(ComptaEspece.type == t)
    if mode and mode.strip():
        m = mode.strip().upper()
        if m not in ESPECE_MODES:
            raise HTTPException(status_code=400, detail="mode invalide : ESPECES, BANQUE ou CHEQUE attendu")
        query = query.filter(ComptaEspece.mode == m)
    if statut and statut.strip():
        s = statut.strip().upper()
        if s not in ESPECE_STATUTS:
            raise HTTPException(status_code=400, detail="statut invalide")
        query = query.filter(ComptaEspece.statut == s)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(
            PDV.numero_pdv.ilike(like),
            PDV.nom.ilike(like),
            ComptaEspece.num_recu.ilike(like),
            ComptaEspece.num_cheque.ilike(like),
            ComptaEspece.nom_banque.ilike(like),
            ComptaEspece.motif.ilike(like),
            User.nom.ilike(like),
            User.prenom.ilike(like),
        ))

    dt_from = _parse_query_date(depuis, end=False)
    dt_to = _parse_query_date(jusqu_a, end=True)
    if dt_from is not None:
        query = query.filter(ComptaEspece.date >= dt_from.date())
    if dt_to is not None:
        query = query.filter(ComptaEspece.date <= dt_to.date())

    count = query.count()
    totals = (
        query
        .filter(ComptaEspece.statut != "ANNULEE")
        .with_entities(
            func.count(ComptaEspece.id),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .first()
    )
    nb_operations = int(totals[0] or 0) if totals else 0
    total_rentrees = int(totals[1] or 0) if totals else 0
    total_sorties = int(totals[2] or 0) if totals else 0

    rows = (
        query.order_by(
            ComptaEspece.date.desc(),
            ComptaEspece.created_at.desc(),
            ComptaEspece.id.desc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )
    now = datetime.utcnow()
    items = [
        _espece_item(espece, pdv_obj, auteur, now)
        for espece, pdv_obj, auteur in rows
    ]
    return {
        "count": count,
        "items": items,
        "totaux": {
            "nb_operations": nb_operations,
            "total_rentrees": total_rentrees,
            "total_sorties": total_sorties,
            "solde_especes": total_rentrees - total_sorties,
        },
    }


@router.get("/especes/resume")
def resume_especes(
    date: Optional[str] = Query(None),
    gestionnaire: Optional[str] = Query(None),
    superviseur: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    if date is not None and str(date).strip():
        target = _parse_date_operation(date)
    else:
        target = date_cls.today()

    query = (
        db.query(ComptaEspece, PDV)
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .filter(
            ComptaEspece.date == target,
            ComptaEspece.statut != "ANNULEE",
        )
    )
    query = _apply_pdv_scope(query, current_user, role)
    if gestionnaire and gestionnaire.strip():
        query = query.filter(PDV.gestionnaire.ilike(f"%{gestionnaire.strip()}%"))
    if superviseur and superviseur.strip():
        query = query.filter(PDV.superviseur.ilike(f"%{superviseur.strip()}%"))

    totaux = (
        query.with_entities(
            func.count(ComptaEspece.id),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        ).first()
    )
    nb_operations = int(totaux[0] or 0) if totaux else 0
    total_rentrees = int(totaux[1] or 0) if totaux else 0
    total_sorties = int(totaux[2] or 0) if totaux else 0

    par_mode_rows = (
        query.with_entities(
            ComptaEspece.mode,
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .group_by(ComptaEspece.mode)
        .all()
    )
    par_mode_map = {
        m: {"rentrees": 0, "sorties": 0} for m in ESPECE_MODES
    }
    for mode_row, rentrees, sorties in par_mode_rows:
        m = str(mode_row or "").upper()
        par_mode_map.setdefault(m, {"rentrees": 0, "sorties": 0})
        par_mode_map[m] = {
            "rentrees": int(rentrees or 0),
            "sorties": int(sorties or 0),
        }
    par_mode = [
        {
            "mode": m,
            "montant": vals["rentrees"] - vals["sorties"],
            "rentrees": vals["rentrees"],
            "sorties": vals["sorties"],
        }
        for m, vals in par_mode_map.items()
    ]

    par_sup_rows = (
        query.with_entities(
            PDV.superviseur,
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .group_by(PDV.superviseur)
        .all()
    )
    par_superviseur = [
        {
            "superviseur": sup if sup else "Non affecté",
            "rentrees": int(rentrees or 0),
            "sorties": int(sorties or 0),
        }
        for sup, rentrees, sorties in par_sup_rows
    ]
    par_superviseur.sort(key=lambda x: x["superviseur"] or "")

    return {
        "date": target.isoformat(),
        "nb_operations": nb_operations,
        "total_rentrees": total_rentrees,
        "total_sorties": total_sorties,
        "solde_especes": total_rentrees - total_sorties,
        "par_mode": par_mode,
        "par_superviseur": par_superviseur,
    }


@router.get("/especes/{espece_id}/historique")
def historique_espece(
    espece_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    espece, _pdv = _charger_espece_autorisee(db, espece_id, current_user, role)
    rows = (
        db.query(ComptaAudit, User)
        .outerjoin(User, User.id == ComptaAudit.auteur_id)
        .filter(
            ComptaAudit.table_nom == ESPECE_AUDIT_TABLE,
            ComptaAudit.enregistrement_id == espece.id,
        )
        .order_by(ComptaAudit.created_at.desc(), ComptaAudit.id.desc())
        .all()
    )
    items = [
        {
            "id": audit.id,
            "table_nom": audit.table_nom,
            "enregistrement_id": audit.enregistrement_id,
            "action": audit.action,
            "ancienne_valeur": audit.ancienne_valeur,
            "nouvelle_valeur": audit.nouvelle_valeur,
            "auteur_id": audit.auteur_id,
            "auteur_nom": _display_user(auteur),
            "created_at": _iso(audit.created_at),
        }
        for audit, auteur in rows
    ]
    return {"count": len(items), "items": items}


# ─────────────────────────────────────────────────────────────────────────────
# Lot 3 — Journées superviseur, déclaration du solde et validation gestionnaire
# ─────────────────────────────────────────────────────────────────────────────

JOURNEE_STATUTS = ("EN_ATTENTE", "APPROUVEE", "APPROUVEE_ECART", "REJETEE")
JOURNEE_VERROUILLE_STATUTS = ("APPROUVEE", "APPROUVEE_ECART")
JOURNEE_AUDIT_TABLE = "compta_journees"
# Les rôles à accès complet (admin/manager/rc/conformité) voient tout le réseau.
JOURNEE_ROLES = {
    "gestionnaire", "superviseur", "admin", "manager", "rc", "conformite",
}
JOURNEE_VALIDATION_ROLES = {
    "gestionnaire", "admin", "manager", "rc", "conformite",
}
JOURNEE_FULL_ROLES = {"admin", "manager", "rc", "conformite"}


def _require_journee_scope(user: User) -> str:
    """Rôles autorisés pour le Lot 3 (conformité et autres rôles refusés)."""
    role = _role(user)
    if role not in JOURNEE_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Validation des journées non autorisée pour ce rôle",
        )
    return role


def _users_by_role(db: Session, role_name: str) -> list:
    return [u for u in db.query(User).all() if _role(u) == role_name]


def _resolve_user_by_role(db: Session, name: str, role_name: str, users=None):
    """Retrouve un utilisateur d'un rôle donné à partir d'un nom libre."""
    if not _norm_name(name):
        return None
    pool = users if users is not None else _users_by_role(db, role_name)
    for u in pool:
        if _same_name(_user_full_name(u), name):
            return u
    target = _norm_name(name)
    for u in pool:
        if _norm_name(u.nom) == target:
            return u
    return None


def _resolve_superviseur(db: Session, name: str):
    return _resolve_user_by_role(db, name, "superviseur")


def _superviseur_dans_perimetre_gestionnaire(
    db: Session, sup_id: Optional[int], sup_nom: Optional[str], gestionnaire: User,
) -> bool:
    if _norm_name(sup_nom):
        exists = (
            db.query(PDV.id)
            .filter(
                _name_eq(PDV.gestionnaire, _user_full_name(gestionnaire)),
                _name_eq(PDV.superviseur, sup_nom),
            )
            .first()
        )
        if exists is not None:
            return True
    if sup_id is not None:
        exists = (
            db.query(ComptaJournee.id)
            .filter(
                ComptaJournee.superviseur_id == sup_id,
                ComptaJournee.gestionnaire_id == gestionnaire.id,
            )
            .first()
        )
        if exists is not None:
            return True
    return False


def _resolve_gestionnaire_id_pour_superviseur(
    db: Session, sup_nom: Optional[str],
) -> Optional[int]:
    if not _norm_name(sup_nom):
        return None
    rows = (
        db.query(PDV.gestionnaire)
        .filter(
            _name_eq(PDV.superviseur, sup_nom),
            PDV.gestionnaire.isnot(None),
        )
        .distinct()
        .all()
    )
    gestionnaires = _users_by_role(db, "gestionnaire")
    for (nom_gest,) in rows:
        if not _norm_name(nom_gest):
            continue
        user = _resolve_user_by_role(db, nom_gest, "gestionnaire", gestionnaires)
        if user is not None:
            return user.id
    return None


def _journee_dans_liste(
    journees: list, sup_id: Optional[int], sup_nom: Optional[str],
) -> Optional[ComptaJournee]:
    """Même résolution que ``_journee_pour_superviseur`` sans requête par ligne."""
    if sup_id is not None:
        for journee in journees:
            if journee.superviseur_id == int(sup_id):
                return journee
    if _norm_name(sup_nom):
        for journee in journees:
            if _same_name(journee.superviseur_nom, sup_nom):
                return journee
    return None


def _journee_pour_superviseur(
    db: Session, sup_id: Optional[int], sup_nom: Optional[str], date_op: date_cls,
) -> Optional[ComptaJournee]:
    if sup_id is not None:
        journee = (
            db.query(ComptaJournee)
            .filter(
                ComptaJournee.superviseur_id == sup_id,
                ComptaJournee.date == date_op,
            )
            .first()
        )
        if journee is not None:
            return journee
    if _norm_name(sup_nom):
        return (
            db.query(ComptaJournee)
            .filter(
                ComptaJournee.date == date_op,
                _name_eq(ComptaJournee.superviseur_nom, sup_nom),
            )
            .first()
        )
    return None


def _totaux_especes_superviseur(
    db: Session, superviseur_nom: Optional[str], date_op: date_cls,
) -> dict:
    """Totaux des opérations espèces VALIDE du superviseur pour une date."""
    empty = {
        "nb_operations": 0,
        "total_rentrees": 0,
        "total_sorties": 0,
        "solde_especes": 0,
    }
    if not _norm_name(superviseur_nom):
        return empty
    row = (
        db.query(
            func.count(ComptaEspece.id),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .filter(
            ComptaEspece.date == date_op,
            ComptaEspece.statut == "VALIDE",
            _name_eq(PDV.superviseur, superviseur_nom),
        )
        .first()
    )
    nb = int(row[0] or 0) if row else 0
    rentrees = int(row[1] or 0) if row else 0
    sorties = int(row[2] or 0) if row else 0
    return {
        "nb_operations": nb,
        "total_rentrees": rentrees,
        "total_sorties": sorties,
        "solde_especes": rentrees - sorties,
    }


def _totaux_especes_par_superviseur(db: Session, date_op: date_cls) -> list:
    """Totaux VALIDE du jour regroupés par superviseur (une seule requête)."""
    rows = (
        db.query(
            PDV.superviseur,
            func.count(ComptaEspece.id),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .filter(
            ComptaEspece.date == date_op,
            ComptaEspece.statut == "VALIDE",
        )
        .group_by(PDV.superviseur)
        .all()
    )
    return [
        (
            nom,
            {
                "nb_operations": int(nb or 0),
                "total_rentrees": int(rentrees or 0),
                "total_sorties": int(sorties or 0),
                "solde_especes": int(rentrees or 0) - int(sorties or 0),
            },
        )
        for nom, nb, rentrees, sorties in rows
    ]


def _totaux_depuis_liste(totaux_list: list, superviseur_nom: Optional[str]) -> dict:
    """Additionne les lignes de ``_totaux_especes_par_superviseur`` du périmètre nommé."""
    total = {
        "nb_operations": 0,
        "total_rentrees": 0,
        "total_sorties": 0,
        "solde_especes": 0,
    }
    if not _norm_name(superviseur_nom):
        return total
    for nom, totaux in totaux_list:
        if not _same_name(nom, superviseur_nom):
            continue
        total["nb_operations"] += totaux["nb_operations"]
        total["total_rentrees"] += totaux["total_rentrees"]
        total["total_sorties"] += totaux["total_sorties"]
        total["solde_especes"] += totaux["solde_especes"]
    return total


def _par_mode_especes_superviseur(
    db: Session, superviseur_nom: Optional[str], date_op: date_cls,
) -> list:
    par_mode = {m: {"rentrees": 0, "sorties": 0} for m in ESPECE_MODES}
    if _norm_name(superviseur_nom):
        rows = (
            db.query(
                ComptaEspece.mode,
                func.coalesce(func.sum(case(
                    (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
                )), 0),
                func.coalesce(func.sum(case(
                    (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
                )), 0),
            )
            .join(PDV, PDV.id == ComptaEspece.pdv_id)
            .filter(
                ComptaEspece.date == date_op,
                ComptaEspece.statut == "VALIDE",
                _name_eq(PDV.superviseur, superviseur_nom),
            )
            .group_by(ComptaEspece.mode)
            .all()
        )
        for mode, rentrees, sorties in rows:
            key = str(mode or "").upper()
            par_mode[key] = {
                "rentrees": int(rentrees or 0),
                "sorties": int(sorties or 0),
            }
    return [
        {
            "mode": m,
            "rentrees": vals["rentrees"],
            "sorties": vals["sorties"],
            "montant": vals["rentrees"] - vals["sorties"],
        }
        for m, vals in par_mode.items()
    ]


def _especes_valides_superviseur(
    db: Session, superviseur_nom: Optional[str], date_op: date_cls,
) -> list:
    if not _norm_name(superviseur_nom):
        return []
    rows = (
        db.query(ComptaEspece, PDV, User)
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .outerjoin(User, User.id == ComptaEspece.auteur_id)
        .filter(
            ComptaEspece.date == date_op,
            ComptaEspece.statut == "VALIDE",
            _name_eq(PDV.superviseur, superviseur_nom),
        )
        .order_by(ComptaEspece.created_at.asc(), ComptaEspece.id.asc())
        .all()
    )
    now = datetime.utcnow()
    return [
        _espece_item(espece, pdv_obj, auteur, now)
        for espece, pdv_obj, auteur in rows
    ]


def _journee_snapshot(journee: Optional[ComptaJournee]) -> dict:
    if journee is None:
        return {}
    return {
        "id": journee.id,
        "superviseur_id": journee.superviseur_id,
        "superviseur_nom": journee.superviseur_nom,
        "date": _iso(journee.date),
        "solde_declare": (
            int(journee.solde_declare)
            if journee.solde_declare is not None else None
        ),
        "total_rentrees": int(journee.total_rentrees or 0),
        "total_sorties": int(journee.total_sorties or 0),
        "solde_especes": int(journee.solde_especes or 0),
        "nb_operations": int(journee.nb_operations or 0),
        "ecart": int(journee.ecart) if journee.ecart is not None else None,
        "statut": journee.statut,
        "motif": journee.motif,
        "gestionnaire_id": journee.gestionnaire_id,
        "valide_par_id": journee.valide_par_id,
        "date_validation": _iso(journee.date_validation),
        "created_at": _iso(journee.created_at),
        "updated_at": _iso(journee.updated_at),
    }


def _auditer_journee(
    db: Session,
    journee: ComptaJournee,
    action: str,
    auteur_id: Optional[int],
    ancienne,
    nouvelle,
) -> None:
    db.add(ComptaAudit(
        table_nom=JOURNEE_AUDIT_TABLE,
        enregistrement_id=journee.id,
        action=action,
        ancienne_valeur=ancienne,
        nouvelle_valeur=nouvelle,
        auteur_id=auteur_id,
        created_at=datetime.utcnow(),
    ))


def _journee_item(
    journee: Optional[ComptaJournee],
    superviseur_id: Optional[int],
    superviseur_nom: Optional[str],
    date_op: date_cls,
    totaux: dict,
    valide_par_nom: Optional[str] = None,
) -> dict:
    solde_declare = None
    if journee is not None and journee.solde_declare is not None:
        solde_declare = int(journee.solde_declare)
    solde_especes = int(totaux.get("solde_especes", 0))
    ecart = (solde_especes - solde_declare) if solde_declare is not None else None
    return {
        "id": journee.id if journee is not None else None,
        "superviseur_id": (
            superviseur_id if superviseur_id is not None
            else (journee.superviseur_id if journee is not None else None)
        ),
        "superviseur_nom": (
            superviseur_nom
            or (journee.superviseur_nom if journee is not None else None)
        ),
        "date": date_op.isoformat(),
        "nb_operations": int(totaux.get("nb_operations", 0)),
        "total_rentrees": int(totaux.get("total_rentrees", 0)),
        "total_sorties": int(totaux.get("total_sorties", 0)),
        "solde_especes": solde_especes,
        "solde_declare": solde_declare,
        "ecart": ecart,
        "statut": journee.statut if journee is not None else "EN_ATTENTE",
        "motif": journee.motif if journee is not None else None,
        "gestionnaire_id": journee.gestionnaire_id if journee is not None else None,
        "valide_par_id": journee.valide_par_id if journee is not None else None,
        "valide_par_nom": valide_par_nom,
        "date_validation": (
            _iso(journee.date_validation)
            if journee is not None and journee.date_validation is not None else None
        ),
        "created_at": (
            _iso(journee.created_at)
            if journee is not None and journee.created_at is not None else None
        ),
        "updated_at": (
            _iso(journee.updated_at)
            if journee is not None and journee.updated_at is not None else None
        ),
    }


def _journal_journee(db: Session, journee_id: Optional[int]) -> list:
    if journee_id is None:
        return []
    rows = (
        db.query(ComptaAudit, User)
        .outerjoin(User, User.id == ComptaAudit.auteur_id)
        .filter(
            ComptaAudit.table_nom == JOURNEE_AUDIT_TABLE,
            ComptaAudit.enregistrement_id == journee_id,
        )
        .order_by(ComptaAudit.created_at.desc(), ComptaAudit.id.desc())
        .all()
    )
    return [
        {
            "id": audit.id,
            "table_nom": audit.table_nom,
            "enregistrement_id": audit.enregistrement_id,
            "action": audit.action,
            "ancienne_valeur": audit.ancienne_valeur,
            "nouvelle_valeur": audit.nouvelle_valeur,
            "auteur_id": audit.auteur_id,
            "auteur_nom": _display_user(auteur),
            "created_at": _iso(audit.created_at),
        }
        for audit, auteur in rows
    ]


def _journee_verrouillee_pour_pdv(
    db: Session, pdv: Optional[PDV], date_op: date_cls,
) -> Optional[ComptaJournee]:
    if pdv is None:
        return None
    nom = (pdv.superviseur or "").strip()
    if not nom:
        return None
    sup = _resolve_superviseur(db, nom)
    journee = _journee_pour_superviseur(
        db, sup.id if sup is not None else None, nom, date_op,
    )
    if journee is not None and journee.statut in JOURNEE_VERROUILLE_STATUTS:
        return journee
    return None


def _verifier_journee_verrouillee(
    db: Session,
    pdv: Optional[PDV],
    date_op: date_cls,
    user: User,
    role: str,
    motif: Optional[str],
):
    """Retourne l'override admin éventuel, ou lève 403 si la journée est verrouillée."""
    journee = _journee_verrouillee_pour_pdv(db, pdv, date_op)
    if journee is None:
        return None
    est_admin = role == "admin" or _role(user) == "admin"
    if est_admin:
        motif_clean = str(motif or "").strip()
        if not motif_clean:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Motif obligatoire (paramètre motif) pour intervenir sur une "
                    "journée approuvée en tant qu'administrateur."
                ),
            )
        return {"journee": journee, "motif": motif_clean}
    raise HTTPException(
        status_code=403,
        detail=(
            f"Journée du {date_op.isoformat()} approuvée et verrouillée : "
            "modification des opérations espèces impossible. "
            "Seul un administrateur peut intervenir (avec un motif)."
        ),
    )


def _auditer_override_journee(
    db: Session,
    override,
    espece_id: int,
    operation: str,
    user: User,
    now: datetime,
) -> None:
    if not override:
        return
    journee = override["journee"]
    motif = override["motif"]
    ancienne = {
        "journee_id": journee.id,
        "journee_date": _iso(journee.date),
        "journee_statut": journee.statut,
        "operation": operation,
        "espece_id": espece_id,
    }
    nouvelle = {"motif": motif, "operation": operation, "espece_id": espece_id}
    db.add(ComptaAudit(
        table_nom=ESPECE_AUDIT_TABLE,
        enregistrement_id=espece_id,
        action="ADMIN_OVERRIDE",
        ancienne_valeur=ancienne,
        nouvelle_valeur=nouvelle,
        auteur_id=user.id,
        created_at=now,
    ))
    db.add(ComptaAudit(
        table_nom=JOURNEE_AUDIT_TABLE,
        enregistrement_id=journee.id,
        action="ADMIN_OVERRIDE",
        ancienne_valeur=ancienne,
        nouvelle_valeur=nouvelle,
        auteur_id=user.id,
        created_at=now,
    ))
    # La journée approuvée reste verrouillée, mais ses totaux suivent l'opération
    # exceptionnelle autorisée par l'admin.
    totaux = _totaux_especes_superviseur(db, journee.superviseur_nom, journee.date)
    journee.total_rentrees = totaux["total_rentrees"]
    journee.total_sorties = totaux["total_sorties"]
    journee.solde_especes = totaux["solde_especes"]
    journee.nb_operations = totaux["nb_operations"]
    if journee.solde_declare is not None:
        journee.ecart = totaux["solde_especes"] - int(journee.solde_declare)
    else:
        journee.ecart = None
    journee.updated_at = now


class JourneeDeclareBody(BaseModel):
    date: str
    solde_declare: int
    superviseur_id: Optional[int] = None


class JourneeValiderBody(BaseModel):
    decision: str
    motif: Optional[str] = None


class JourneeMotifBody(BaseModel):
    motif: Optional[str] = None


@router.post("/journees/declarer")
def declarer_journee(
    body: JourneeDeclareBody,
    superviseur_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Déclare / corrige le solde de fin de journée du superviseur (upsert)."""
    role = _require_journee_scope(current_user)
    date_op = _parse_date_operation(body.date)
    target_sup_id = (
        body.superviseur_id if body.superviseur_id is not None else superviseur_id
    )
    if isinstance(body.solde_declare, bool):
        raise HTTPException(status_code=400, detail="solde_declare invalide")
    try:
        solde = int(body.solde_declare)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="solde_declare invalide")
    if solde < 0:
        raise HTTPException(
            status_code=400,
            detail="Le solde déclaré doit être supérieur ou égal à 0",
        )

    if role == "superviseur":
        if target_sup_id is not None and int(target_sup_id) != current_user.id:
            raise HTTPException(
                status_code=403,
                detail="Un superviseur ne peut déclarer que son propre solde",
            )
        target = current_user
    elif role in JOURNEE_FULL_ROLES:
        if target_sup_id is None:
            raise HTTPException(
                status_code=400,
                detail="superviseur_id est obligatoire pour déclarer le solde d'un superviseur",
            )
        target = db.query(User).filter(User.id == int(target_sup_id)).first()
        if target is None:
            raise HTTPException(status_code=404, detail="Superviseur introuvable")
        if _role(target) != "superviseur":
            raise HTTPException(
                status_code=400,
                detail="L'utilisateur ciblé n'est pas un superviseur",
            )
    else:
        raise HTTPException(
            status_code=403,
            detail=(
                "Seul le superviseur (ou un administrateur pour lui) peut déclarer "
                "son solde du jour"
            ),
        )

    sup_nom = _user_full_name(target) or (target.nom or "")
    if not _norm_name(sup_nom):
        raise HTTPException(status_code=400, detail="Nom du superviseur introuvable")

    journee = (
        db.query(ComptaJournee)
        .filter(
            ComptaJournee.superviseur_id == target.id,
            ComptaJournee.date == date_op,
        )
        .first()
    )
    now = datetime.utcnow()
    ancienne = _journee_snapshot(journee)
    action = "UPDATE"
    if journee is None:
        action = "CREATE"
        journee = ComptaJournee(
            superviseur_id=target.id,
            superviseur_nom=sup_nom,
            date=date_op,
            solde_declare=solde,
            statut="EN_ATTENTE",
            created_at=now,
            updated_at=now,
        )
        db.add(journee)
    else:
        if journee.statut in JOURNEE_VERROUILLE_STATUTS:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Journée approuvée et verrouillée : un administrateur doit la "
                    "rouvrir avant toute modification du solde déclaré."
                ),
            )
        if journee.statut == "REJETEE":
            journee.statut = "EN_ATTENTE"
            journee.motif = None
            journee.valide_par_id = None
            journee.date_validation = None
        journee.superviseur_nom = sup_nom
        journee.solde_declare = solde

    totaux = _totaux_especes_superviseur(db, sup_nom, date_op)
    journee.total_rentrees = totaux["total_rentrees"]
    journee.total_sorties = totaux["total_sorties"]
    journee.solde_especes = totaux["solde_especes"]
    journee.nb_operations = totaux["nb_operations"]
    journee.ecart = totaux["solde_especes"] - solde
    if journee.gestionnaire_id is None:
        journee.gestionnaire_id = _resolve_gestionnaire_id_pour_superviseur(db, sup_nom)
    journee.updated_at = now

    try:
        db.flush()
        _auditer_journee(
            db, journee, action, current_user.id, ancienne, _journee_snapshot(journee),
        )
        db.commit()
        db.refresh(journee)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail=f"Déclaration du solde impossible : {exc}",
        )
    return _journee_item(
        journee, target.id, journee.superviseur_nom, date_op, totaux,
    )


@router.get("/journees")
def lister_journees(
    date: Optional[str] = Query(None),
    gestionnaire: Optional[str] = Query(None),
    statut: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_journee_scope(current_user)
    if date is not None and str(date).strip():
        date_op = _parse_date_operation(date)
    else:
        date_op = date_cls.today()

    all_users = db.query(User).all()
    users_by_id = {u.id: u for u in all_users}
    superviseur_users = [u for u in all_users if _role(u) == "superviseur"]

    # Clé -> {id, nom}. La clé "nom" sert aux superviseurs sans compte utilisateur.
    superviseurs = {}

    def _add_sup(sup_id, sup_nom):
        if sup_id is not None:
            user = users_by_id.get(int(sup_id))
            nom = _user_full_name(user) if user is not None else sup_nom
            superviseurs[("id", int(sup_id))] = {
                "id": int(sup_id),
                "nom": nom or sup_nom,
            }
        elif _norm_name(sup_nom):
            key = ("nom", _norm_name(sup_nom))
            if key not in superviseurs:
                superviseurs[key] = {"id": None, "nom": str(sup_nom).strip()}

    if role == "superviseur":
        _add_sup(current_user.id, _user_full_name(current_user))
    elif role == "gestionnaire":
        noms = [
            r[0] for r in (
                db.query(PDV.superviseur)
                .filter(
                    _name_eq(PDV.gestionnaire, _user_full_name(current_user)),
                    PDV.superviseur.isnot(None),
                    func.trim(PDV.superviseur) != "",
                )
                .distinct()
                .all()
            )
        ]
        for nom in noms:
            sup = _resolve_user_by_role(
                db, nom, "superviseur", superviseur_users,
            )
            if sup is not None:
                _add_sup(sup.id, _user_full_name(sup))
            else:
                _add_sup(None, nom)
        for j in (
            db.query(ComptaJournee)
            .filter(
                ComptaJournee.date == date_op,
                ComptaJournee.gestionnaire_id == current_user.id,
            )
            .all()
        ):
            _add_sup(j.superviseur_id, j.superviseur_nom)
    else:  # admin / manager / rc : tout le réseau
        for u in superviseur_users:
            _add_sup(u.id, _user_full_name(u))
        for j in (
            db.query(ComptaJournee)
            .filter(ComptaJournee.date == date_op)
            .all()
        ):
            _add_sup(j.superviseur_id, j.superviseur_nom)

    filtre_gest = _norm_name(gestionnaire) if gestionnaire else ""
    if filtre_gest and filtre_gest.isdigit():
        gu = users_by_id.get(int(filtre_gest))
        if gu is not None:
            filtre_gest = _norm_name(_user_full_name(gu))
    if filtre_gest:
        allowed_names = set()
        for nom_pdv, gest_pdv in (
            db.query(PDV.superviseur, PDV.gestionnaire)
            .filter(PDV.superviseur.isnot(None))
            .all()
        ):
            gest_norm = _norm_name(gest_pdv)
            if not gest_norm:
                continue
            if (
                filtre_gest in _name_variants(gest_pdv)
                or filtre_gest in gest_norm
            ):
                allowed_names.add(_norm_name(nom_pdv))
        superviseurs = {
            k: v for k, v in superviseurs.items()
            if _norm_name(v["nom"]) in allowed_names
        }

    statut_f = _norm_name(statut).upper() if statut else ""
    if statut_f:
        statut_ascii = (
            unicodedata.normalize("NFKD", statut_f)
            .encode("ascii", "ignore")
            .decode("ascii")
        )
        if statut_ascii in ("TOUTES", "TOUS", "ALL"):
            allowed_statuts = None
        elif statut_ascii == "APPROUVEES":
            allowed_statuts = {"APPROUVEE", "APPROUVEE_ECART"}
        elif statut_ascii == "REJETEES":
            allowed_statuts = {"REJETEE"}
        elif statut_ascii in JOURNEE_STATUTS:
            allowed_statuts = {statut_ascii}
        else:
            raise HTTPException(status_code=400, detail="statut invalide")
    else:
        allowed_statuts = None

    # Préchargement unique des journées et des totaux du jour : la liste des
    # superviseurs ne déclenche plus de requête par ligne (N+1).
    journees_date = (
        db.query(ComptaJournee)
        .filter(ComptaJournee.date == date_op)
        .all()
    )
    totaux_date = _totaux_especes_par_superviseur(db, date_op)

    items = []
    for sup in superviseurs.values():
        sid = sup["id"]
        nom = sup["nom"]
        journee = _journee_dans_liste(journees_date, sid, nom)
        nom_effectif = nom or (
            journee.superviseur_nom if journee is not None else None
        )
        totaux = _totaux_depuis_liste(totaux_date, nom_effectif)
        valide_par_nom = None
        if journee is not None and journee.valide_par_id is not None:
            vu = users_by_id.get(journee.valide_par_id)
            valide_par_nom = _display_user(vu) if vu is not None else None
        item = _journee_item(
            journee, sid, nom_effectif, date_op, totaux, valide_par_nom,
        )
        if allowed_statuts is not None and item["statut"] not in allowed_statuts:
            continue
        items.append(item)

    items.sort(key=lambda it: _norm_name(it.get("superviseur_nom")))
    return {"date": date_op.isoformat(), "count": len(items), "items": items}


@router.get("/journees/{superviseur_id}/{date}")
def detail_journee(
    superviseur_id: int,
    date: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_journee_scope(current_user)
    date_op = _parse_date_operation(date)
    target = db.query(User).filter(User.id == superviseur_id).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Superviseur introuvable")
    if role == "superviseur":
        if target.id != current_user.id:
            raise HTTPException(
                status_code=403,
                detail="Un superviseur ne peut consulter que sa propre journée",
            )
    elif role == "gestionnaire":
        if not _superviseur_dans_perimetre_gestionnaire(
            db, target.id, _user_full_name(target), current_user,
        ):
            raise HTTPException(
                status_code=403, detail="Superviseur hors de votre périmètre",
            )

    journee = _journee_pour_superviseur(
        db, target.id, _user_full_name(target), date_op,
    )
    nom_effectif = (
        journee.superviseur_nom
        if journee is not None and journee.superviseur_nom
        else (_user_full_name(target) or target.nom)
    )
    totaux = _totaux_especes_superviseur(db, nom_effectif, date_op)
    par_mode = _par_mode_especes_superviseur(db, nom_effectif, date_op)
    valide_par_nom = None
    if journee is not None and journee.valide_par_id is not None:
        vu = db.query(User).filter(User.id == journee.valide_par_id).first()
        valide_par_nom = _display_user(vu)
    header = _journee_item(
        journee, target.id, nom_effectif, date_op, totaux, valide_par_nom,
    )
    especes = _especes_valides_superviseur(db, nom_effectif, date_op)
    journal = _journal_journee(
        db, journee.id if journee is not None else None,
    )
    return {
        **header,
        "especes": especes,
        "par_mode": par_mode,
        "totaux_par_mode": par_mode,
        "totaux": totaux,
        "journal": journal,
    }


@router.post("/journees/{superviseur_id}/{date}/valider")
def valider_journee(
    superviseur_id: int,
    date: str,
    body: JourneeValiderBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_journee_scope(current_user)
    if role not in JOURNEE_VALIDATION_ROLES:
        raise HTTPException(
            status_code=403,
            detail=(
                "Validation réservée au gestionnaire (son périmètre), à un "
                "administrateur, un manager ou un rc"
            ),
        )
    date_op = _parse_date_operation(date)
    target = db.query(User).filter(User.id == superviseur_id).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Superviseur introuvable")
    if role == "gestionnaire" and not _superviseur_dans_perimetre_gestionnaire(
        db, target.id, _user_full_name(target), current_user,
    ):
        raise HTTPException(
            status_code=403, detail="Superviseur hors de votre périmètre",
        )

    decision = str(body.decision or "").strip().upper()
    if decision not in ("APPROUVER", "APPROUVER_ECART", "REJETER"):
        raise HTTPException(
            status_code=400,
            detail="decision invalide : APPROUVER, APPROUVER_ECART ou REJETER attendu",
        )
    motif = str(body.motif).strip() if body.motif is not None else ""

    sup_nom = _user_full_name(target) or (target.nom or "")
    journee = (
        db.query(ComptaJournee)
        .filter(
            ComptaJournee.superviseur_id == target.id,
            ComptaJournee.date == date_op,
        )
        .first()
    )
    if journee is not None and journee.statut in JOURNEE_VERROUILLE_STATUTS:
        raise HTTPException(
            status_code=409,
            detail=(
                "Journée déjà approuvée et verrouillée : seul un administrateur "
                "peut la rouvrir."
            ),
        )

    nom_effectif = (
        journee.superviseur_nom
        if journee is not None and journee.superviseur_nom else sup_nom
    )
    totaux = _totaux_especes_superviseur(db, nom_effectif, date_op)
    solde_declare = None
    if journee is not None and journee.solde_declare is not None:
        solde_declare = int(journee.solde_declare)
    ecart = (
        totaux["solde_especes"] - solde_declare
        if solde_declare is not None else None
    )

    if decision == "APPROUVER":
        if ecart is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Impossible d'approuver : aucun solde déclaré pour cette "
                    "journée (écart non calculable)."
                ),
            )
        if ecart != 0:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Impossible d'approuver : écart non nul ({ecart} FCFA). "
                    "Utilisez APPROUVER_ECART avec un motif, ou REJETER."
                ),
            )
        nouveau_statut = "APPROUVEE"
        nouveau_motif = None
    elif decision == "APPROUVER_ECART":
        if ecart is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Impossible d'approuver avec écart : aucun solde déclaré "
                    "pour cette journée (écart non calculable)."
                ),
            )
        if ecart == 0:
            raise HTTPException(
                status_code=400,
                detail=(
                    "L'écart est nul : utilisez APPROUVER (sans motif) plutôt "
                    "qu'APPROUVER_ECART."
                ),
            )
        if not motif:
            raise HTTPException(
                status_code=400,
                detail="Motif obligatoire pour approuver avec écart",
            )
        nouveau_statut = "APPROUVEE_ECART"
        nouveau_motif = motif
    else:
        if not motif:
            raise HTTPException(
                status_code=400,
                detail="Motif obligatoire pour rejeter la journée",
            )
        nouveau_statut = "REJETEE"
        nouveau_motif = motif

    now = datetime.utcnow()
    created = False
    if journee is None:
        created = True
        journee = ComptaJournee(
            superviseur_id=target.id,
            superviseur_nom=nom_effectif,
            date=date_op,
            solde_declare=None,
            statut="EN_ATTENTE",
            gestionnaire_id=_resolve_gestionnaire_id_pour_superviseur(
                db, nom_effectif,
            ),
            created_at=now,
            updated_at=now,
        )
        db.add(journee)
        ancienne = None
    else:
        ancienne = _journee_snapshot(journee)

    journee.total_rentrees = totaux["total_rentrees"]
    journee.total_sorties = totaux["total_sorties"]
    journee.solde_especes = totaux["solde_especes"]
    journee.nb_operations = totaux["nb_operations"]
    journee.ecart = ecart
    journee.statut = nouveau_statut
    journee.motif = nouveau_motif
    journee.valide_par_id = current_user.id
    journee.date_validation = now
    journee.updated_at = now
    if role == "gestionnaire":
        journee.gestionnaire_id = current_user.id

    try:
        db.flush()
        _auditer_journee(
            db, journee, "VALIDATE", current_user.id,
            ancienne, _journee_snapshot(journee),
        )
        db.commit()
        db.refresh(journee)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail=f"Validation de la journée impossible : {exc}",
        )
    return _journee_item(
        journee, target.id, nom_effectif, date_op, totaux,
        _display_user(current_user),
    )


@router.post("/journees/{superviseur_id}/{date}/rouvrir")
def rouvrir_journee(
    superviseur_id: int,
    date: str,
    body: Optional[JourneeMotifBody] = None,
    motif: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_journee_scope(current_user)
    if role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Seul un administrateur peut rouvrir une journée approuvée",
        )
    motif_val = ""
    if body is not None and body.motif is not None:
        motif_val = str(body.motif).strip()
    if not motif_val and motif is not None:
        motif_val = str(motif).strip()
    if not motif_val:
        raise HTTPException(
            status_code=400,
            detail="Motif obligatoire pour rouvrir une journée",
        )
    date_op = _parse_date_operation(date)
    target = db.query(User).filter(User.id == superviseur_id).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Superviseur introuvable")
    journee = (
        db.query(ComptaJournee)
        .filter(
            ComptaJournee.superviseur_id == target.id,
            ComptaJournee.date == date_op,
        )
        .first()
    )
    if journee is None:
        raise HTTPException(status_code=404, detail="Journée introuvable")
    if journee.statut not in JOURNEE_VERROUILLE_STATUTS:
        raise HTTPException(
            status_code=400,
            detail="Seule une journée approuvée (ou approuvée avec écart) peut être rouverte",
        )

    now = datetime.utcnow()
    ancienne = _journee_snapshot(journee)
    nom_effectif = journee.superviseur_nom or _user_full_name(target)
    totaux = _totaux_especes_superviseur(db, nom_effectif, date_op)
    journee.total_rentrees = totaux["total_rentrees"]
    journee.total_sorties = totaux["total_sorties"]
    journee.solde_especes = totaux["solde_especes"]
    journee.nb_operations = totaux["nb_operations"]
    if journee.solde_declare is not None:
        journee.ecart = totaux["solde_especes"] - int(journee.solde_declare)
    else:
        journee.ecart = None
    journee.statut = "EN_ATTENTE"
    journee.motif = None
    journee.valide_par_id = None
    journee.date_validation = None
    journee.updated_at = now

    try:
        db.flush()
        nouvelle = _journee_snapshot(journee)
        nouvelle["motif_rouverture"] = motif_val
        _auditer_journee(
            db, journee, "REOPEN", current_user.id, ancienne, nouvelle,
        )
        db.commit()
        db.refresh(journee)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail=f"Réouverture de la journée impossible : {exc}",
        )
    return _journee_item(
        journee, target.id, nom_effectif, date_op, totaux,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Lot 4 — Tableau de bord, rapports, journal d'audit, imports en retard
# ─────────────────────────────────────────────────────────────────────────────

RAPPORT_GESTIONNAIRE_ROLES = {"admin", "manager", "rc", "conformite"}
AUDIT_TABLE_LABELS = {
    "compta_especes": "Opérations espèces",
    "compta_journees": "Journées superviseur",
}


def _groupe_nom(value):
    """Retourne (clé normalisée, libellé affiché) pour un regroupement."""
    raw = str(value or "").strip()
    return (_norm_name(raw) or "__non_affecte__", raw or "Non affecté")


def _day_bounds_utc(day=None):
    """Bornes [début, fin) de la journée UTC (Mali = UTC+0)."""
    today = day or datetime.utcnow().date()
    start = datetime(today.year, today.month, today.day)
    return start, start + timedelta(days=1)


def _apply_journee_scope(query, db: Session, user: User, role: str):
    """Restreint une requête sur ComptaJournee au périmètre de l'appelant."""
    if role == "superviseur":
        conds = [ComptaJournee.superviseur_id == user.id]
        nom = _user_full_name(user)
        if _norm_name(nom):
            conds.append(_name_eq(ComptaJournee.superviseur_nom, nom))
        return query.filter(or_(*conds))
    if role == "gestionnaire":
        nom = _user_full_name(user)
        conds = [ComptaJournee.gestionnaire_id == user.id]
        rows = (
            db.query(PDV.superviseur)
            .filter(
                _name_eq(PDV.gestionnaire, nom),
                PDV.superviseur.isnot(None),
            )
            .distinct()
            .all()
        )
        for (sup_nom,) in rows:
            if _norm_name(sup_nom):
                conds.append(_name_eq(ComptaJournee.superviseur_nom, sup_nom))
        return query.filter(or_(*conds))
    return query


def _gestionnaires_actifs_perimetre(db: Session, user: User, role: str) -> list:
    """Gestionnaires actifs entrant dans le périmètre de l'appelant."""
    actifs = [
        u for u in db.query(User).filter(User.is_active.is_(True)).all()
        if _role(u) == "gestionnaire"
    ]
    if role in FULL_ACCESS_ROLES:
        return actifs
    if role == "gestionnaire":
        return [u for u in actifs if u.id == user.id]
    if role == "superviseur":
        rows = (
            db.query(PDV.gestionnaire)
            .filter(
                _name_eq(PDV.superviseur, _user_full_name(user)),
                PDV.gestionnaire.isnot(None),
            )
            .distinct()
            .all()
        )
        variants = set()
        for (nom,) in rows:
            variants.update(_name_variants(nom))
        return [
            u for u in actifs
            if set(_name_variants(_user_full_name(u))) & variants
        ]
    return []


def _imports_du_jour(db: Session, day=None) -> dict:
    """{user_id: dernière date d'import} pour les imports du jour (UTC)."""
    start, end = _day_bounds_utc(day)
    gid = func.coalesce(ComptaImport.gestionnaire_id, ComptaImport.created_by)
    rows = (
        db.query(gid.label("gid"), func.max(ComptaImport.date_import))
        .filter(
            ComptaImport.date_import >= start,
            ComptaImport.date_import < end,
            or_(
                ComptaImport.statut.is_(None),
                ComptaImport.statut != "ERREUR",
            ),
        )
        .group_by(gid)
        .all()
    )
    return {int(user_id): dt for user_id, dt in rows if user_id is not None}


def _dernieres_dates_import(db: Session) -> dict:
    """{user_id: dernière date d'import connue} (hors imports en erreur)."""
    gid = func.coalesce(ComptaImport.gestionnaire_id, ComptaImport.created_by)
    rows = (
        db.query(gid.label("gid"), func.max(ComptaImport.date_import))
        .filter(or_(
            ComptaImport.statut.is_(None),
            ComptaImport.statut != "ERREUR",
        ))
        .group_by(gid)
        .all()
    )
    return {int(user_id): dt for user_id, dt in rows if user_id is not None}


def _trouver_compte_gestionnaire_par_nom(
    db: Session, nom: Optional[str], users: Optional[list] = None,
):
    """Retourne le compte utilisateur correspondant à un nom de gestionnaire.

    Les PDV stockent le gestionnaire en texte libre : on compare les variantes
    « prénom nom » / « nom prénom » et on privilégie un compte gestionnaire actif.
    """
    variantes = set(_name_variants(nom))
    if not variantes:
        return None
    if users is None:
        users = db.query(User).all()
    meilleur = None
    for candidat in users:
        if not (set(_name_variants(_user_full_name(candidat))) & variantes):
            continue
        if _role(candidat) == "gestionnaire":
            if candidat.is_active:
                return candidat
            if meilleur is None:
                meilleur = candidat
        elif meilleur is None:
            meilleur = candidat
    return meilleur


def _resoudre_filtres_dashboard(
    db: Session,
    user: User,
    role: str,
    gestionnaire: Optional[str],
    gestionnaire_id: Optional[int],
    superviseur: Optional[str],
):
    """Filtres effectifs du tableau de bord.

    - gestionnaire connecté : son propre nom est imposé (tout filtre ignoré) ;
    - superviseur connecté : son propre nom est imposé (tout filtre ignoré) ;
    - rôle à accès complet : filtre libre par nom de gestionnaire et/ou de
      superviseur (``gestionnaire_id`` accepté en complément de ``gestionnaire``).
    """
    nom_gestionnaire = (
        str(gestionnaire).strip()
        if gestionnaire is not None and str(gestionnaire).strip() else None
    )
    nom_superviseur = (
        str(superviseur).strip()
        if superviseur is not None and str(superviseur).strip() else None
    )
    gestionnaire_uid = None

    if role == "gestionnaire":
        nom_gestionnaire = _user_full_name(user) or None
        nom_superviseur = None
        gestionnaire_uid = user.id
    elif role == "superviseur":
        nom_gestionnaire = None
        nom_superviseur = _user_full_name(user) or None
    else:
        if gestionnaire_id is not None:
            cible = db.query(User).filter(User.id == int(gestionnaire_id)).first()
            if cible is not None:
                nom_gestionnaire = _user_full_name(cible) or nom_gestionnaire
                gestionnaire_uid = cible.id
        if nom_gestionnaire and gestionnaire_uid is None:
            cible = _trouver_compte_gestionnaire_par_nom(db, nom_gestionnaire)
            if cible is not None:
                nom_gestionnaire = _user_full_name(cible) or nom_gestionnaire
                gestionnaire_uid = cible.id

    return nom_gestionnaire, nom_superviseur, gestionnaire_uid


def _apply_dashboard_pdv_filters(
    query, nom_gestionnaire: Optional[str], nom_superviseur: Optional[str],
):
    """Restreint une requête jointe à PDV aux filtres gestionnaire/superviseur."""
    if nom_gestionnaire:
        query = query.filter(_name_eq(PDV.gestionnaire, nom_gestionnaire))
    if nom_superviseur:
        query = query.filter(_name_eq(PDV.superviseur, nom_superviseur))
    return query


def _apply_dashboard_journee_filters(
    query,
    pdv_rows: list,
    nom_gestionnaire: Optional[str],
    nom_superviseur: Optional[str],
):
    """Restreint les journées aux superviseurs des PDV du périmètre filtré."""
    if not nom_gestionnaire and not nom_superviseur:
        return query
    variantes_superviseurs = set()
    for row in pdv_rows:
        # pdv_rows : (id, numero_pdv, nom, superviseur, gestionnaire)
        variantes_superviseurs.update(_name_variants(row[3]))
    if not variantes_superviseurs:
        return query.filter(ComptaJournee.id == -1)
    return query.filter(or_(*[
        func.lower(func.trim(ComptaJournee.superviseur_nom)) == variante
        for variante in sorted(variantes_superviseurs)
    ]))


@router.get("/dashboard/filtres")
def dashboard_filtres(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Listes déroulantes du tableau de bord, limitées au périmètre appelant."""
    role = _require_scope(current_user)

    pdv_query = db.query(PDV.gestionnaire, PDV.superviseur)
    pdv_query = _apply_pdv_scope(pdv_query, current_user, role)
    rows = pdv_query.all()

    # Affichage canonique des gestionnaires (nom du compte si retrouvé).
    users = db.query(User).all()
    affichage_gestionnaire = {}
    gestionnaires = {}
    for gest_raw, _sup_raw in rows:
        nom = str(gest_raw or "").strip()
        if not nom:
            continue
        cle = _norm_name(nom)
        if cle in affichage_gestionnaire:
            continue
        compte = _trouver_compte_gestionnaire_par_nom(db, nom, users)
        libelle = _user_full_name(compte) if compte is not None else nom
        affichage_gestionnaire[cle] = libelle
        cle_dedup = ("compte", compte.id) if compte is not None else ("nom", cle)
        if cle_dedup not in gestionnaires:
            gestionnaires[cle_dedup] = {
                "id": compte.id if compte is not None else None,
                "nom_complet": libelle,
            }

    # Une entrée par couple (superviseur, gestionnaire) distinct dans les PDV.
    superviseurs = {}
    for gest_raw, sup_raw in rows:
        nom_sup = str(sup_raw or "").strip()
        if not nom_sup:
            continue
        nom_gest = str(gest_raw or "").strip()
        libelle_gest = affichage_gestionnaire.get(_norm_name(nom_gest), nom_gest or None)
        cle = (_norm_name(nom_sup), _norm_name(libelle_gest))
        if cle not in superviseurs:
            superviseurs[cle] = {
                "nom": nom_sup,
                "gestionnaire": libelle_gest,
            }

    liste_gestionnaires = sorted(
        gestionnaires.values(),
        key=lambda it: _norm_name(it["nom_complet"]),
    )
    liste_superviseurs = sorted(
        superviseurs.values(),
        key=lambda it: (_norm_name(it["nom"]), _norm_name(it["gestionnaire"])),
    )
    return {
        "gestionnaires": liste_gestionnaires,
        "superviseurs": liste_superviseurs,
    }


@router.get("/dashboard")
def dashboard(
    gestionnaire: Optional[str] = Query(None),
    gestionnaire_id: Optional[int] = Query(None),
    superviseur: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Indicateurs consolidés du module Comptabilité (périmètre appelant).

    Filtres optionnels ``gestionnaire`` (nom) / ``gestionnaire_id`` (id compte)
    et ``superviseur`` (nom). Les rôles restreints sont toujours ramenés à leur
    propre périmètre. Sans filtre, le comportement reste inchangé.
    """
    role = _require_scope(current_user)
    now = datetime.utcnow()

    nom_gestionnaire, nom_superviseur, _gestionnaire_uid = (
        _resoudre_filtres_dashboard(
            db, current_user, role, gestionnaire, gestionnaire_id, superviseur,
        )
    )
    filtres_dashboard_actifs = bool(nom_gestionnaire or nom_superviseur)

    # ── PDV du périmètre ────────────────────────────────────────────────────
    pdv_query = db.query(
        PDV.id, PDV.numero_pdv, PDV.nom, PDV.superviseur, PDV.gestionnaire,
    )
    pdv_query = _apply_pdv_scope(pdv_query, current_user, role)
    pdv_query = _apply_dashboard_pdv_filters(
        pdv_query, nom_gestionnaire, nom_superviseur,
    )
    pdv_rows = pdv_query.all()
    nb_pdv = len(pdv_rows)
    pdv_meta = {row[0]: row for row in pdv_rows}

    # ── Totaux UV (lignes) ──────────────────────────────────────────────────
    uv_query = (
        db.query(
            func.coalesce(func.sum(ComptaLigneUV.envoie), 0),
            func.coalesce(func.sum(ComptaLigneUV.retour), 0),
        )
        .join(PDV, PDV.id == ComptaLigneUV.pdv_id)
    )
    uv_query = _apply_pdv_scope(uv_query, current_user, role)
    uv_query = _apply_dashboard_pdv_filters(
        uv_query, nom_gestionnaire, nom_superviseur,
    )
    uv_totaux = uv_query.first() or (0, 0)
    total_envoie = int(uv_totaux[0] or 0)
    total_retour = int(uv_totaux[1] or 0)
    solde_uv_total = total_envoie - total_retour

    # ── Créances / avoirs par PDV ───────────────────────────────────────────
    solde_query = (
        db.query(
            ComptaLigneUV.pdv_id,
            func.coalesce(func.sum(ComptaLigneUV.envoie), 0).label("envoie"),
            func.coalesce(func.sum(ComptaLigneUV.retour), 0).label("retour"),
            func.max(ComptaLigneUV.date_heure).label("derniere"),
        )
        .join(PDV, PDV.id == ComptaLigneUV.pdv_id)
    )
    solde_query = _apply_pdv_scope(solde_query, current_user, role)
    solde_query = _apply_dashboard_pdv_filters(
        solde_query, nom_gestionnaire, nom_superviseur,
    )
    solde_rows = solde_query.group_by(ComptaLigneUV.pdv_id).all()

    nb_creances = 0
    nb_avoirs = 0
    montant_creances = 0
    montant_avoirs = 0
    creances = []
    for pdv_id, envoie, retour, derniere in solde_rows:
        solde = int(envoie or 0) - int(retour or 0)
        if solde > 0:
            nb_creances += 1
            montant_creances += solde
            meta = pdv_meta.get(pdv_id)
            if meta is None:
                continue
            derniere_dt = _naive(derniere) if derniere is not None else None
            jours = (
                max(0, (now - derniere_dt).days)
                if derniere_dt is not None else None
            )
            creances.append({
                "pdv_id": pdv_id,
                "numero_pdv": meta[1],
                "pdv_nom": meta[2],
                "superviseur": meta[3],
                "gestionnaire": meta[4],
                "solde_uv": solde,
                "jours_creance": jours,
            })
        elif solde < 0:
            nb_avoirs += 1
            montant_avoirs += abs(solde)

    creances.sort(key=lambda it: (-it["solde_uv"], it["numero_pdv"] or ""))
    top_creances = creances[:10]

    # ── Espèces (hors ANNULEE) ──────────────────────────────────────────────
    esp_query = (
        db.query(
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .filter(or_(
            ComptaEspece.statut.is_(None),
            ComptaEspece.statut != "ANNULEE",
        ))
    )
    esp_query = _apply_pdv_scope(esp_query, current_user, role)
    esp_query = _apply_dashboard_pdv_filters(
        esp_query, nom_gestionnaire, nom_superviseur,
    )
    esp_totaux = esp_query.first() or (0, 0)
    total_rentrees = int(esp_totaux[0] or 0)
    total_sorties = int(esp_totaux[1] or 0)
    solde_especes_total = total_rentrees - total_sorties

    # ── Regroupements espèces par superviseur / gestionnaire ────────────────
    par_sup_map = {}
    par_gest_map = {}
    for pdv_id, _num_pdv, _nom_pdv, sup_raw, gest_raw in pdv_rows:
        sup_key, sup_display = _groupe_nom(sup_raw)
        gest_key, gest_display = _groupe_nom(gest_raw)
        if sup_key not in par_sup_map:
            par_sup_map[sup_key] = {
                "superviseur": sup_display,
                "rentrees": 0,
                "sorties": 0,
                "nb_operations": 0,
            }
        if gest_key not in par_gest_map:
            par_gest_map[gest_key] = {
                "gestionnaire": gest_display,
                "rentrees": 0,
                "sorties": 0,
                "nb_pdv": 0,
            }
        par_gest_map[gest_key]["nb_pdv"] += 1

    group_query = (
        db.query(
            PDV.superviseur,
            PDV.gestionnaire,
            func.count(ComptaEspece.id),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .filter(or_(
            ComptaEspece.statut.is_(None),
            ComptaEspece.statut != "ANNULEE",
        ))
    )
    group_query = _apply_pdv_scope(group_query, current_user, role)
    group_query = _apply_dashboard_pdv_filters(
        group_query, nom_gestionnaire, nom_superviseur,
    )
    for sup_raw, gest_raw, nb_ops, rentrees, sorties in group_query.group_by(
        PDV.superviseur, PDV.gestionnaire,
    ).all():
        sup_key, sup_display = _groupe_nom(sup_raw)
        gest_key, gest_display = _groupe_nom(gest_raw)
        sup_item = par_sup_map.setdefault(sup_key, {
            "superviseur": sup_display,
            "rentrees": 0,
            "sorties": 0,
            "nb_operations": 0,
        })
        sup_item["rentrees"] += int(rentrees or 0)
        sup_item["sorties"] += int(sorties or 0)
        sup_item["nb_operations"] += int(nb_ops or 0)
        gest_item = par_gest_map.setdefault(gest_key, {
            "gestionnaire": gest_display,
            "rentrees": 0,
            "sorties": 0,
            "nb_pdv": 0,
        })
        gest_item["rentrees"] += int(rentrees or 0)
        gest_item["sorties"] += int(sorties or 0)

    par_superviseur = sorted(
        par_sup_map.values(), key=lambda x: _norm_name(x["superviseur"]),
    )
    if role in RAPPORT_GESTIONNAIRE_ROLES:
        par_gestionnaire = sorted(
            par_gest_map.values(), key=lambda x: _norm_name(x["gestionnaire"]),
        )
    else:
        par_gestionnaire = []

    # ── Validations en attente ──────────────────────────────────────────────
    journee_query = db.query(func.count(ComptaJournee.id)).filter(
        ComptaJournee.statut == "EN_ATTENTE",
    )
    journee_query = _apply_journee_scope(
        journee_query, db, current_user, role,
    )
    # Les rôles restreints sont déjà filtrés par _apply_journee_scope ; on
    # n'ajoute le filtre PDV que pour un accès complet réellement filtré.
    filtres_a_appliquer = role in FULL_ACCESS_ROLES and filtres_dashboard_actifs
    if filtres_a_appliquer:
        journee_query = _apply_dashboard_journee_filters(
            journee_query, pdv_rows, nom_gestionnaire, nom_superviseur,
        )
    validations_en_attente = int(journee_query.scalar() or 0)

    # ── Imports du jour / en retard ─────────────────────────────────────────
    gestionnaires = _gestionnaires_actifs_perimetre(db, current_user, role)
    if filtres_a_appliquer:
        # Ne compter que les gestionnaires rattachés aux PDV du périmètre
        # sélectionné (le nom du gestionnaire est stocké sur le PDV).
        variantes_gestionnaires = set()
        for row in pdv_rows:
            variantes_gestionnaires.update(_name_variants(row[4]))
        gestionnaires = [
            u for u in gestionnaires
            if set(_name_variants(_user_full_name(u))) & variantes_gestionnaires
        ]
    imports_jour = _imports_du_jour(db)
    imports_aujourdhui = sum(1 for u in gestionnaires if u.id in imports_jour)
    imports_en_retard = sum(1 for u in gestionnaires if u.id not in imports_jour)

    # ── Dernière transaction ────────────────────────────────────────────────
    last_query = (
        db.query(ComptaLigneUV, PDV)
        .join(PDV, PDV.id == ComptaLigneUV.pdv_id)
    )
    last_query = _apply_pdv_scope(last_query, current_user, role)
    last_query = _apply_dashboard_pdv_filters(
        last_query, nom_gestionnaire, nom_superviseur,
    )
    last_row = (
        last_query
        .order_by(ComptaLigneUV.date_heure.desc(), ComptaLigneUV.id.desc())
        .first()
    )
    derniere_transaction = None
    if last_row is not None:
        ligne, pdv_obj = last_row
        derniere_transaction = {
            "date_heure": _iso(ligne.date_heure),
            "numero_pdv": ligne.numero_pdv or pdv_obj.numero_pdv,
        }

    return {
        "nb_pdv": nb_pdv,
        "total_envoie": total_envoie,
        "total_retour": total_retour,
        "solde_uv_total": solde_uv_total,
        "total_rentrees": total_rentrees,
        "total_sorties": total_sorties,
        "solde_especes_total": solde_especes_total,
        "nb_creances": nb_creances,
        "nb_avoirs": nb_avoirs,
        "montant_creances": montant_creances,
        "montant_avoirs": montant_avoirs,
        "top_creances": top_creances,
        "validations_en_attente": validations_en_attente,
        "imports_aujourdhui": imports_aujourdhui,
        "imports_en_retard": imports_en_retard,
        "derniere_transaction": derniere_transaction,
        "par_superviseur": par_superviseur,
        "par_gestionnaire": par_gestionnaire,
    }


def _parse_rapport_periode(depuis, jusqu_a):
    dt_from = (
        _parse_query_date(depuis, end=False)
        if depuis is not None and str(depuis).strip() else None
    )
    dt_to = (
        _parse_query_date(jusqu_a, end=True)
        if jusqu_a is not None and str(jusqu_a).strip() else None
    )
    return dt_from, dt_to


def _rapport_groupes(
    db: Session,
    user: User,
    role: str,
    dt_from,
    dt_to,
    group_by: str,
) -> list:
    """Agrégat UV + espèces + journées, par superviseur ou par gestionnaire."""
    pdv_query = db.query(PDV.id, PDV.superviseur, PDV.gestionnaire)
    pdv_query = _apply_pdv_scope(pdv_query, user, role)
    pdv_rows = pdv_query.all()

    def nouveau_groupe(display):
        return {
            "display": display,
            "autres": set(),
            "nb_pdv": 0,
            "total_envoie": 0,
            "total_retour": 0,
            "total_rentrees": 0,
            "total_sorties": 0,
            "nb_operations": 0,
            "nb_journees_approuvees": 0,
            "nb_journees_rejetees": 0,
            "gestionnaire_keys": set(),
        }

    sup_groups = {}
    gest_groups = {}
    sup_variants = {}
    gest_variants = {}

    for _pdv_id, sup_raw, gest_raw in pdv_rows:
        sup_key, sup_display = _groupe_nom(sup_raw)
        gest_key, gest_display = _groupe_nom(gest_raw)
        sg = sup_groups.get(sup_key)
        if sg is None:
            sg = nouveau_groupe(sup_display)
            sup_groups[sup_key] = sg
        sg["nb_pdv"] += 1
        sg["autres"].add(gest_display)
        sg["gestionnaire_keys"].add(gest_key)
        gg = gest_groups.get(gest_key)
        if gg is None:
            gg = nouveau_groupe(gest_display)
            gest_groups[gest_key] = gg
        gg["nb_pdv"] += 1
        gg["autres"].add(sup_display)
        for v in _name_variants(sup_raw):
            sup_variants[v] = sup_key
        for v in _name_variants(gest_raw):
            gest_variants[v] = gest_key

    for key, group in sup_groups.items():
        for v in _name_variants(group["display"]):
            sup_variants[v] = key
    for key, group in gest_groups.items():
        for v in _name_variants(group["display"]):
            gest_variants[v] = key

    # ── UV ──────────────────────────────────────────────────────────────────
    uv_query = (
        db.query(
            PDV.superviseur,
            PDV.gestionnaire,
            func.coalesce(func.sum(ComptaLigneUV.envoie), 0),
            func.coalesce(func.sum(ComptaLigneUV.retour), 0),
        )
        .join(PDV, PDV.id == ComptaLigneUV.pdv_id)
    )
    if dt_from is not None:
        uv_query = uv_query.filter(ComptaLigneUV.date_heure >= dt_from)
    if dt_to is not None:
        uv_query = uv_query.filter(ComptaLigneUV.date_heure <= dt_to)
    uv_query = _apply_pdv_scope(uv_query, user, role)
    for sup_raw, gest_raw, envoie, retour in uv_query.group_by(
        PDV.superviseur, PDV.gestionnaire,
    ).all():
        sup_key, sup_display = _groupe_nom(sup_raw)
        gest_key, gest_display = _groupe_nom(gest_raw)
        sg = sup_groups.setdefault(
            sup_key, nouveau_groupe(sup_display),
        )
        sg["total_envoie"] += int(envoie or 0)
        sg["total_retour"] += int(retour or 0)
        sg["gestionnaire_keys"].add(gest_key)
        gg = gest_groups.setdefault(
            gest_key, nouveau_groupe(gest_display),
        )
        gg["total_envoie"] += int(envoie or 0)
        gg["total_retour"] += int(retour or 0)

    # ── Espèces (hors ANNULEE) ──────────────────────────────────────────────
    esp_query = (
        db.query(
            PDV.superviseur,
            PDV.gestionnaire,
            func.count(ComptaEspece.id),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "RENTREE", ComptaEspece.montant), else_=0,
            )), 0),
            func.coalesce(func.sum(case(
                (ComptaEspece.type == "SORTIE", ComptaEspece.montant), else_=0,
            )), 0),
        )
        .join(PDV, PDV.id == ComptaEspece.pdv_id)
        .filter(or_(
            ComptaEspece.statut.is_(None),
            ComptaEspece.statut != "ANNULEE",
        ))
    )
    if dt_from is not None:
        esp_query = esp_query.filter(ComptaEspece.date >= dt_from.date())
    if dt_to is not None:
        esp_query = esp_query.filter(ComptaEspece.date <= dt_to.date())
    esp_query = _apply_pdv_scope(esp_query, user, role)
    for sup_raw, gest_raw, nb_ops, rentrees, sorties in esp_query.group_by(
        PDV.superviseur, PDV.gestionnaire,
    ).all():
        sup_key, sup_display = _groupe_nom(sup_raw)
        gest_key, gest_display = _groupe_nom(gest_raw)
        sg = sup_groups.setdefault(
            sup_key, nouveau_groupe(sup_display),
        )
        sg["nb_operations"] += int(nb_ops or 0)
        sg["total_rentrees"] += int(rentrees or 0)
        sg["total_sorties"] += int(sorties or 0)
        gg = gest_groups.setdefault(
            gest_key, nouveau_groupe(gest_display),
        )
        gg["nb_operations"] += int(nb_ops or 0)
        gg["total_rentrees"] += int(rentrees or 0)
        gg["total_sorties"] += int(sorties or 0)

    # ── Journées superviseurs (approuvées / rejetées) ───────────────────────
    jq = db.query(ComptaJournee)
    if dt_from is not None:
        jq = jq.filter(ComptaJournee.date >= dt_from.date())
    if dt_to is not None:
        jq = jq.filter(ComptaJournee.date <= dt_to.date())
    jq = _apply_journee_scope(jq, db, user, role)
    jrows = jq.all()

    user_gest_key = {}
    gest_user_ids = {
        j.gestionnaire_id for j in jrows if j.gestionnaire_id is not None
    }
    if gest_user_ids:
        for u in db.query(User).filter(User.id.in_(gest_user_ids)).all():
            for v in _name_variants(_user_full_name(u)):
                if v in gest_variants:
                    user_gest_key[u.id] = gest_variants[v]
                    break

    for j in jrows:
        statut = str(j.statut or "").upper()
        if statut not in ("APPROUVEE", "APPROUVEE_ECART", "REJETEE"):
            continue
        sup_key = None
        for v in _name_variants(j.superviseur_nom):
            if v in sup_variants:
                sup_key = sup_variants[v]
                break
        if sup_key is not None and sup_key in sup_groups:
            if statut == "REJETEE":
                sup_groups[sup_key]["nb_journees_rejetees"] += 1
            else:
                sup_groups[sup_key]["nb_journees_approuvees"] += 1

        cibles = []
        if j.gestionnaire_id is not None:
            gk = user_gest_key.get(j.gestionnaire_id)
            if gk is not None:
                cibles = [gk]
        if not cibles and sup_key is not None and sup_key in sup_groups:
            cibles = list(sup_groups[sup_key]["gestionnaire_keys"])
        for gk in cibles:
            if gk not in gest_groups:
                continue
            if statut == "REJETEE":
                gest_groups[gk]["nb_journees_rejetees"] += 1
            else:
                gest_groups[gk]["nb_journees_approuvees"] += 1

    source = gest_groups if group_by == "gestionnaire" else sup_groups
    items = []
    for group in source.values():
        autres = ", ".join(
            sorted(x for x in group["autres"] if x)
        ) or "—"
        if group_by == "gestionnaire":
            superviseur = autres
            gestionnaire = group["display"]
        else:
            superviseur = group["display"]
            gestionnaire = autres
        total_envoie = int(group["total_envoie"])
        total_retour = int(group["total_retour"])
        total_rentrees = int(group["total_rentrees"])
        total_sorties = int(group["total_sorties"])
        items.append({
            "superviseur": superviseur,
            "gestionnaire": gestionnaire,
            "nb_pdv": int(group["nb_pdv"]),
            "total_envoie": total_envoie,
            "total_retour": total_retour,
            "solde_uv": total_envoie - total_retour,
            "total_rentrees": total_rentrees,
            "total_sorties": total_sorties,
            "solde_especes": total_rentrees - total_sorties,
            "nb_operations": int(group["nb_operations"]),
            "nb_journees_approuvees": int(group["nb_journees_approuvees"]),
            "nb_journees_rejetees": int(group["nb_journees_rejetees"]),
        })
    primaire = "gestionnaire" if group_by == "gestionnaire" else "superviseur"
    secondaire = "superviseur" if group_by == "gestionnaire" else "gestionnaire"
    items.sort(key=lambda it: (
        _norm_name(it[primaire]), _norm_name(it[secondaire]),
    ))
    return items


@router.get("/rapports/superviseurs")
def rapport_superviseurs(
    depuis: Optional[str] = Query(None),
    jusqu_a: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    dt_from, dt_to = _parse_rapport_periode(depuis, jusqu_a)
    items = _rapport_groupes(
        db, current_user, role, dt_from, dt_to, "superviseur",
    )
    return {"depuis": depuis, "jusqu_a": jusqu_a, "items": items}


@router.get("/rapports/gestionnaires")
def rapport_gestionnaires(
    depuis: Optional[str] = Query(None),
    jusqu_a: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    if role not in RAPPORT_GESTIONNAIRE_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Rapport par gestionnaire réservé à l'admin, au manager et au RC",
        )
    dt_from, dt_to = _parse_rapport_periode(depuis, jusqu_a)
    items = _rapport_groupes(
        db, current_user, role, dt_from, dt_to, "gestionnaire",
    )
    return {"depuis": depuis, "jusqu_a": jusqu_a, "items": items}


@router.get("/audit")
def journal_audit(
    table: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    depuis: Optional[str] = Query(None),
    jusqu_a: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if _role(current_user) not in FULL_ACCESS_ROLES:
        raise HTTPException(
            status_code=403,
            detail=(
                "Journal d'audit réservé aux rôles à accès complet "
                "(admin, manager, rc, conformité)"
            ),
        )
    query = db.query(ComptaAudit, User).outerjoin(
        User, User.id == ComptaAudit.auteur_id,
    )
    if table is not None and str(table).strip():
        query = query.filter(
            func.lower(ComptaAudit.table_nom) == str(table).strip().lower(),
        )
    if action is not None and str(action).strip():
        query = query.filter(
            ComptaAudit.action == str(action).strip().upper(),
        )
    dt_from = (
        _parse_query_date(depuis, end=False)
        if depuis is not None and str(depuis).strip() else None
    )
    dt_to = (
        _parse_query_date(jusqu_a, end=True)
        if jusqu_a is not None and str(jusqu_a).strip() else None
    )
    if dt_from is not None:
        query = query.filter(ComptaAudit.created_at >= dt_from)
    if dt_to is not None:
        query = query.filter(ComptaAudit.created_at <= dt_to)

    count = query.count()
    rows = (
        query.order_by(
            ComptaAudit.created_at.desc(), ComptaAudit.id.desc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )
    items = [
        {
            "id": audit.id,
            "table_nom": audit.table_nom,
            "enregistrement_id": audit.enregistrement_id,
            "action": audit.action,
            "ancienne_valeur": audit.ancienne_valeur,
            "nouvelle_valeur": audit.nouvelle_valeur,
            "auteur_id": audit.auteur_id,
            "auteur_nom": _display_user(auteur),
            "created_at": _iso(audit.created_at),
        }
        for audit, auteur in rows
    ]
    return {"count": count, "items": items}


@router.get("/imports/retard")
def imports_en_retard(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Gestionnaires actifs n'ayant pas importé aujourd'hui (UTC)."""
    role = _require_scope(current_user)
    gestionnaires = _gestionnaires_actifs_perimetre(db, current_user, role)
    imports_jour = _imports_du_jour(db)
    dernieres = _dernieres_dates_import(db)
    items = []
    for u in gestionnaires:
        if u.id in imports_jour:
            continue
        derniere = dernieres.get(u.id)
        items.append({
            "id": u.id,
            "nom": _user_full_name(u) or u.nom,
            "derniere_date_import": _iso(derniere) if derniere is not None else None,
        })
    items.sort(key=lambda it: _norm_name(it["nom"]))
    return items


# ─────────────────────────────────────────────────────────────────────────────
# Lot 5 — Trésorerie / caisse des gestionnaires
# ─────────────────────────────────────────────────────────────────────────────

CAISSE_MOUVEMENT_TYPES = ("REMISE_SUPERVISEUR", "TRANSFERT_GESTIONNAIRE")
CAISSE_MOUVEMENT_STATUTS = ("BROUILLON", "VALIDE", "ANNULEE")
CAISSE_AUDIT_TABLE_SOLDE = "compta_caisse_soldes_initiaux"
CAISSE_AUDIT_TABLE_MOUVEMENT = "compta_caisse_mouvements"
CAISSE_DELAI_JOURS = 7


def _nom_caisse(user: Optional[User]) -> str:
    """Nom affiché / stocké d'un gestionnaire (jamais vide)."""
    if user is None:
        return ""
    return _user_full_name(user) or user.email or f"Gestionnaire #{user.id}"


def _valider_montant_caisse(montant, *, positif: bool = True) -> int:
    """Valide et convertit un montant FCFA entier."""
    if isinstance(montant, bool) or montant is None:
        raise HTTPException(status_code=400, detail="montant invalide")
    if isinstance(montant, float) and not montant.is_integer():
        raise HTTPException(
            status_code=400, detail="Le montant doit être un entier (FCFA)",
        )
    try:
        valeur = int(montant)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="montant invalide")
    if positif and valeur <= 0:
        raise HTTPException(
            status_code=400, detail="Le montant doit être supérieur à 0",
        )
    if not positif and valeur < 0:
        raise HTTPException(
            status_code=400, detail="Le montant doit être supérieur ou égal à 0",
        )
    return valeur


def _texte_optionnel_caisse(value, max_len: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    texte = str(value).strip()
    if not texte:
        return None
    return texte[:max_len] if max_len else texte


def _resolve_caisse_gestionnaire(
    db: Session, identifiant, active_only: bool = True,
) -> Optional[User]:
    """Résout un gestionnaire par id ou par nom (variantes tolérées)."""
    if identifiant is None:
        return None
    raw = str(identifiant).strip()
    if not raw:
        return None
    query = db.query(User)
    if active_only:
        query = query.filter(User.is_active.is_(True))
    if raw.isdigit():
        candidat = query.filter(User.id == int(raw)).first()
        if candidat is not None and _role(candidat) == "gestionnaire":
            return candidat
    candidats = [
        u for u in query.all() if _role(u) == "gestionnaire"
    ]
    for u in candidats:
        if _same_name(_nom_caisse(u), raw):
            return u
        if u.email and u.email.lower() == raw.lower():
            return u
    return None


def _param_designe_gestionnaire(identifiant, gestionnaire: User) -> bool:
    """Vrai si le paramètre absent/vide ou désigne bien ce gestionnaire."""
    if identifiant is None:
        return True
    raw = str(identifiant).strip()
    if not raw:
        return True
    if raw.isdigit():
        return int(raw) == int(gestionnaire.id)
    if _same_name(raw, _nom_caisse(gestionnaire)):
        return True
    return bool(
        gestionnaire.email and gestionnaire.email.lower() == raw.lower()
    )


def _solde_initial_pour(
    db: Session, gestionnaire: User,
) -> Optional[ComptaCaisseSoldeInitial]:
    """Dernier solde initial enregistré pour un gestionnaire."""
    nom = _nom_caisse(gestionnaire)
    return (
        db.query(ComptaCaisseSoldeInitial)
        .filter(or_(
            ComptaCaisseSoldeInitial.gestionnaire_id == gestionnaire.id,
            _name_eq(ComptaCaisseSoldeInitial.gestionnaire_nom, nom),
        ))
        .order_by(
            ComptaCaisseSoldeInitial.date_reference.desc(),
            ComptaCaisseSoldeInitial.id.desc(),
        )
        .first()
    )


def _solde_initial_snapshot(row: ComptaCaisseSoldeInitial) -> dict:
    return {
        "id": row.id,
        "gestionnaire_id": row.gestionnaire_id,
        "gestionnaire_nom": row.gestionnaire_nom,
        "date_reference": _iso(row.date_reference),
        "montant": int(row.montant or 0),
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _solde_initial_item(
    row: Optional[ComptaCaisseSoldeInitial], gestionnaire: Optional[User],
) -> dict:
    if row is None:
        return {
            "id": None,
            "gestionnaire_id": gestionnaire.id if gestionnaire else None,
            "gestionnaire_nom": _nom_caisse(gestionnaire) if gestionnaire else None,
            "date_reference": None,
            "montant": None,
            "existe": False,
        }
    item = _solde_initial_snapshot(row)
    item["existe"] = True
    return item


def _mouvement_snapshot(mouvement: ComptaCaisseMouvement) -> dict:
    return {
        "id": mouvement.id,
        "type": mouvement.type,
        "emetteur_id": mouvement.emetteur_id,
        "emetteur_nom": mouvement.emetteur_nom,
        "emetteur_role": mouvement.emetteur_role,
        "destinataire_id": mouvement.destinataire_id,
        "destinataire_nom": mouvement.destinataire_nom,
        "date": _iso(mouvement.date),
        "montant": int(mouvement.montant or 0),
        "num_recu": mouvement.num_recu,
        "motif": mouvement.motif,
        "statut": mouvement.statut,
        "modifiable_jusqu_a": _iso(mouvement.modifiable_jusqu_a),
        "auteur_id": mouvement.auteur_id,
        "created_at": _iso(mouvement.created_at),
        "updated_at": _iso(mouvement.updated_at),
    }


def _mouvement_item(
    mouvement: ComptaCaisseMouvement,
    now: Optional[datetime] = None,
    auteur_nom: Optional[str] = None,
) -> dict:
    now = now or datetime.utcnow()
    until = _naive(mouvement.modifiable_jusqu_a)
    reste_secondes = (until - now).total_seconds() if until is not None else 0
    encore_jours = (
        int(math.ceil(reste_secondes / 86400.0)) if reste_secondes > 0 else 0
    )
    item = _mouvement_snapshot(mouvement)
    item.update({
        "auteur_nom": auteur_nom,
        "modifiable_encore_jours": encore_jours,
        "modifiable": bool(
            mouvement.statut != "ANNULEE"
            and until is not None
            and now <= until
        ),
    })
    return item


def _ajouter_audit_caisse(
    db: Session,
    table_nom: str,
    enregistrement_id: int,
    action: str,
    auteur_id: Optional[int],
    ancienne,
    nouvelle,
) -> None:
    db.add(ComptaAudit(
        table_nom=table_nom,
        enregistrement_id=enregistrement_id,
        action=action,
        ancienne_valeur=ancienne,
        nouvelle_valeur=nouvelle,
        auteur_id=auteur_id,
        created_at=datetime.utcnow(),
    ))


def _ajouter_audit_override_caisse(
    db: Session,
    mouvement: ComptaCaisseMouvement,
    operation: str,
    motif: str,
    user: User,
    now: datetime,
    ancienne=None,
) -> None:
    db.add(ComptaAudit(
        table_nom=CAISSE_AUDIT_TABLE_MOUVEMENT,
        enregistrement_id=mouvement.id,
        action="ADMIN_OVERRIDE",
        ancienne_valeur=ancienne,
        nouvelle_valeur={
            "operation": operation,
            "motif": motif,
            "mouvement_id": mouvement.id,
        },
        auteur_id=user.id,
        created_at=now,
    ))


def _auteur_mouvement(db: Session, mouvement: ComptaCaisseMouvement) -> Optional[str]:
    if mouvement.auteur_id is None:
        return None
    auteur = db.query(User).filter(User.id == mouvement.auteur_id).first()
    return _display_user(auteur)


def _exiger_auteur_ou_admin(
    mouvement: ComptaCaisseMouvement, user: User, role: str,
) -> None:
    if role in FULL_ACCESS_ROLES or mouvement.auteur_id == user.id:
        return
    raise HTTPException(
        status_code=403,
        detail=(
            "Action réservée à l'auteur du mouvement ou à un administrateur "
            "de son périmètre"
        ),
    )


def _dernier_validateur_id(db: Session, mouvement_id: int) -> Optional[int]:
    row = (
        db.query(ComptaAudit.auteur_id)
        .filter(
            ComptaAudit.table_nom == CAISSE_AUDIT_TABLE_MOUVEMENT,
            ComptaAudit.enregistrement_id == mouvement_id,
            ComptaAudit.action == "VALIDATE",
        )
        .order_by(ComptaAudit.id.desc())
        .first()
    )
    if row is None or row[0] is None:
        return None
    return int(row[0])


def _mouvement_valide_par_tiers(
    db: Session, mouvement: ComptaCaisseMouvement, user: User,
) -> bool:
    if mouvement.statut != "VALIDE":
        return False
    validateur = _dernier_validateur_id(db, mouvement.id)
    return validateur is not None and validateur != user.id


def _motif_override_caisse(
    db: Session,
    mouvement: ComptaCaisseMouvement,
    user: User,
    role: str,
    motif: Optional[str],
    now: datetime,
) -> Optional[str]:
    """Contrôle le verrou 7 jours / validation par un tiers.

    Retourne le motif d'override administrateur lorsqu'il est requis, sinon
    ``None``. Lève 403 (non admin) ou 400 (admin sans motif).
    """
    if mouvement.statut == "ANNULEE":
        raise HTTPException(
            status_code=403,
            detail="Mouvement annulé : modification impossible",
        )
    delai_depasse = now > _naive(mouvement.modifiable_jusqu_a)
    valide_par_tiers = _mouvement_valide_par_tiers(db, mouvement, user)
    if not delai_depasse and not valide_par_tiers:
        return None
    if role != "admin":
        if delai_depasse:
            raise HTTPException(
                status_code=403,
                detail="Modification impossible après 7 jours",
            )
        raise HTTPException(
            status_code=403,
            detail=(
                "Mouvement validé par un tiers : modification impossible. "
                "Seul un administrateur peut intervenir (avec un motif)."
            ),
        )
    motif_clean = str(motif or "").strip()
    if not motif_clean:
        raise HTTPException(
            status_code=400,
            detail=(
                "Motif obligatoire (paramètre motif) pour intervenir sur un "
                "mouvement hors délai ou validé par un tiers en tant "
                "qu'administrateur."
            ),
        )
    return motif_clean


class CaisseSoldeInitialBody(BaseModel):
    date_reference: Optional[str] = None
    montant: Optional[int] = None
    gestionnaire_id: Optional[int] = None


class CaisseMouvementCreateBody(BaseModel):
    type: str
    destinataire_id: int
    date: str
    montant: int
    num_recu: Optional[str] = None
    motif: Optional[str] = None


class CaisseMouvementUpdateBody(BaseModel):
    type: Optional[str] = None
    destinataire_id: Optional[int] = None
    date: Optional[str] = None
    montant: Optional[int] = None
    num_recu: Optional[str] = None
    motif: Optional[str] = None


@router.get("/caisse/gestionnaires")
def lister_gestionnaires_caisse(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Gestionnaires actifs sélectionnables pour la trésorerie.

    Accès complet : tous les gestionnaires actifs.
    Superviseur : gestionnaires de son périmètre (PDV supervisés).
    Gestionnaire : tous les gestionnaires actifs (pour choisir un
    destinataire de transfert — la consultation de caisse reste limitée à la
    sienne).
    """
    role = _require_scope(current_user)
    if role == "superviseur":
        users = _gestionnaires_actifs_perimetre(db, current_user, role)
    elif role == "gestionnaire":
        users = [
            u for u in db.query(User).filter(User.is_active.is_(True)).all()
            if _role(u) == "gestionnaire"
        ]
    elif role in FULL_ACCESS_ROLES:
        users = [
            u for u in db.query(User).filter(User.is_active.is_(True)).all()
            if _role(u) == "gestionnaire"
        ]
    else:
        raise HTTPException(
            status_code=403,
            detail="Liste des gestionnaires non autorisée pour ce rôle",
        )
    items = [
        {
            "id": u.id,
            "nom": u.nom,
            "prenom": u.prenom,
            "nom_complet": _nom_caisse(u),
            "email": u.email,
        }
        for u in users
    ]
    items.sort(key=lambda it: _norm_name(it["nom_complet"]))
    return items


@router.get("/caisse/solde-initial")
def lire_solde_initial_caisse(
    gestionnaire: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    if role == "superviseur":
        raise HTTPException(
            status_code=403,
            detail="Solde initial de caisse non accessible pour un superviseur",
        )
    if role == "gestionnaire":
        if not _param_designe_gestionnaire(gestionnaire, current_user):
            raise HTTPException(
                status_code=403,
                detail="Caisse hors de votre périmètre",
            )
        cible = current_user
    elif role in FULL_ACCESS_ROLES:
        if gestionnaire is None or not str(gestionnaire).strip():
            raise HTTPException(
                status_code=400,
                detail="Paramètre gestionnaire obligatoire",
            )
        cible = _resolve_caisse_gestionnaire(db, gestionnaire, active_only=False)
        if cible is None:
            raise HTTPException(status_code=404, detail="Gestionnaire introuvable")
    else:
        raise HTTPException(status_code=403, detail="Accès non autorisé")
    row = _solde_initial_pour(db, cible)
    return _solde_initial_item(row, cible)


@router.post("/caisse/solde-initial")
def enregistrer_solde_initial_caisse(
    body: CaisseSoldeInitialBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Crée le solde initial, ou le modifie (administrateur uniquement)."""
    role = _require_scope(current_user)
    if role == "gestionnaire":
        if (
            body.gestionnaire_id is not None
            and int(body.gestionnaire_id) != int(current_user.id)
        ):
            raise HTTPException(
                status_code=403,
                detail="Un gestionnaire ne peut saisir que sa propre caisse",
            )
        cible = current_user
    elif role in ("admin", "manager", "rc"):
        if body.gestionnaire_id is None:
            raise HTTPException(
                status_code=400, detail="gestionnaire_id obligatoire",
            )
        cible = _resolve_caisse_gestionnaire(
            db, body.gestionnaire_id, active_only=True,
        )
        if cible is None:
            raise HTTPException(
                status_code=400, detail="Gestionnaire introuvable ou inactif",
            )
    else:
        raise HTTPException(
            status_code=403,
            detail="Saisie du solde initial non autorisée pour ce rôle",
        )

    now = datetime.utcnow()
    existant = _solde_initial_pour(db, cible)
    if existant is not None:
        if role != "admin":
            raise HTTPException(
                status_code=403,
                detail=(
                    "Le solde initial ne peut être modifié que par "
                    "l'administrateur"
                ),
            )
        if body.date_reference is None and body.montant is None:
            raise HTTPException(status_code=400, detail="Aucune modification fournie")
        new_date = (
            _parse_date_operation(body.date_reference)
            if body.date_reference is not None
            else existant.date_reference
        )
        new_montant = (
            _valider_montant_caisse(body.montant, positif=False)
            if body.montant is not None
            else int(existant.montant or 0)
        )
        conflit = (
            db.query(ComptaCaisseSoldeInitial)
            .filter(
                ComptaCaisseSoldeInitial.id != existant.id,
                ComptaCaisseSoldeInitial.gestionnaire_nom == existant.gestionnaire_nom,
                ComptaCaisseSoldeInitial.date_reference == new_date,
            )
            .first()
        )
        if conflit is not None:
            raise HTTPException(
                status_code=409,
                detail="Un solde initial existe déjà pour cette date",
            )
        ancienne = _solde_initial_snapshot(existant)
        try:
            existant.date_reference = new_date
            existant.montant = new_montant
            existant.gestionnaire_id = cible.id
            existant.updated_at = now
            db.flush()
            _ajouter_audit_caisse(
                db, CAISSE_AUDIT_TABLE_SOLDE, existant.id, "UPDATE",
                current_user.id, ancienne, _solde_initial_snapshot(existant),
            )
            db.commit()
            db.refresh(existant)
        except HTTPException:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            raise HTTPException(
                status_code=500,
                detail=f"Modification du solde initial impossible : {exc}",
            )
        return _solde_initial_item(existant, cible)

    if body.date_reference is None:
        raise HTTPException(status_code=400, detail="date_reference obligatoire")
    if body.montant is None:
        raise HTTPException(status_code=400, detail="montant obligatoire")
    date_reference = _parse_date_operation(body.date_reference)
    montant = _valider_montant_caisse(body.montant, positif=False)
    row = ComptaCaisseSoldeInitial(
        gestionnaire_id=cible.id,
        gestionnaire_nom=_nom_caisse(cible),
        date_reference=date_reference,
        montant=montant,
        created_by=current_user.id,
        created_at=now,
        updated_at=now,
    )
    try:
        db.add(row)
        db.flush()
        _ajouter_audit_caisse(
            db, CAISSE_AUDIT_TABLE_SOLDE, row.id, "CREATE",
            current_user.id, None, _solde_initial_snapshot(row),
        )
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Un solde initial existe déjà pour ce gestionnaire à cette date",
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Enregistrement du solde initial impossible : {exc}",
        )
    return _solde_initial_item(row, cible)


def _caisse_agregats(db: Session, gestionnaires: list) -> dict:
    """Totaux VALIDE par caisse : remises, transferts reçus/envoyés, nb mouvements."""
    ids = [g.id for g in gestionnaires]
    data = {
        gid: {
            "remises": 0,
            "transferts_recus": 0,
            "transferts_envoyes": 0,
            "nb": 0,
        }
        for gid in ids
    }
    if not ids:
        return data
    mvt = ComptaCaisseMouvement
    recus = (
        db.query(
            mvt.type,
            mvt.destinataire_id,
            func.coalesce(func.sum(mvt.montant), 0),
        )
        .filter(mvt.statut == "VALIDE", mvt.destinataire_id.in_(ids))
        .group_by(mvt.type, mvt.destinataire_id)
        .all()
    )
    for typ, gid, total in recus:
        if gid not in data:
            continue
        if typ == "REMISE_SUPERVISEUR":
            data[gid]["remises"] += int(total or 0)
        elif typ == "TRANSFERT_GESTIONNAIRE":
            data[gid]["transferts_recus"] += int(total or 0)
    envoyes = (
        db.query(mvt.emetteur_id, func.coalesce(func.sum(mvt.montant), 0))
        .filter(
            mvt.statut == "VALIDE",
            mvt.type == "TRANSFERT_GESTIONNAIRE",
            mvt.emetteur_id.in_(ids),
        )
        .group_by(mvt.emetteur_id)
        .all()
    )
    for gid, total in envoyes:
        if gid in data:
            data[gid]["transferts_envoyes"] += int(total or 0)
    nb_emetteur = (
        db.query(mvt.emetteur_id, func.count(mvt.id))
        .filter(mvt.statut != "ANNULEE", mvt.emetteur_id.in_(ids))
        .group_by(mvt.emetteur_id)
        .all()
    )
    for gid, nb in nb_emetteur:
        if gid in data:
            data[gid]["nb"] += int(nb or 0)
    nb_destinataire = (
        db.query(mvt.destinataire_id, func.count(mvt.id))
        .filter(mvt.statut != "ANNULEE", mvt.destinataire_id.in_(ids))
        .group_by(mvt.destinataire_id)
        .all()
    )
    for gid, nb in nb_destinataire:
        if gid in data:
            data[gid]["nb"] += int(nb or 0)
    return data


@router.get("/caisse/soldes")
def lister_soldes_caisse(
    gestionnaire: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    if role == "superviseur":
        raise HTTPException(
            status_code=403,
            detail="Solde de caisse non accessible pour un superviseur",
        )
    if role == "gestionnaire":
        if not _param_designe_gestionnaire(gestionnaire, current_user):
            raise HTTPException(
                status_code=403,
                detail="Caisse hors de votre périmètre",
            )
        cibles = [current_user]
    else:
        if gestionnaire is not None and str(gestionnaire).strip():
            cible = _resolve_caisse_gestionnaire(
                db, gestionnaire, active_only=False,
            )
            if cible is None:
                raise HTTPException(
                    status_code=404, detail="Gestionnaire introuvable",
                )
            cibles = [cible]
        else:
            cibles = _gestionnaires_actifs_perimetre(db, current_user, role)
    cibles = sorted(cibles, key=lambda u: _norm_name(_nom_caisse(u)))
    aggs = _caisse_agregats(db, cibles)
    items = []
    for cible in cibles:
        solde_row = _solde_initial_pour(db, cible)
        solde_initial = int(solde_row.montant or 0) if solde_row else 0
        agg = aggs.get(cible.id, {
            "remises": 0, "transferts_recus": 0,
            "transferts_envoyes": 0, "nb": 0,
        })
        items.append({
            "gestionnaire_id": cible.id,
            "gestionnaire_nom": _nom_caisse(cible),
            "solde_initial": solde_initial,
            "date_reference": (
                _iso(solde_row.date_reference) if solde_row else None
            ),
            "total_remises": agg["remises"],
            "total_transferts_recus": agg["transferts_recus"],
            "total_transferts_envoyes": agg["transferts_envoyes"],
            "solde_caisse": (
                solde_initial
                + agg["remises"]
                + agg["transferts_recus"]
                - agg["transferts_envoyes"]
            ),
            "nb_mouvements": agg["nb"],
        })
    return {"items": items}


@router.post("/caisse/mouvements")
def creer_mouvement_caisse(
    body: CaisseMouvementCreateBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Crée un mouvement de caisse en BROUILLON (aperçu confirmé côté UI)."""
    role = _require_scope(current_user)
    type_norm = str(body.type or "").strip().upper()
    if type_norm not in CAISSE_MOUVEMENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=(
                "type invalide : REMISE_SUPERVISEUR ou "
                "TRANSFERT_GESTIONNAIRE attendu"
            ),
        )
    if type_norm == "REMISE_SUPERVISEUR":
        if role != "superviseur":
            raise HTTPException(
                status_code=403,
                detail="Seul un superviseur peut créer une remise superviseur",
            )
    else:
        if role != "gestionnaire":
            raise HTTPException(
                status_code=403,
                detail=(
                    "Seul un gestionnaire peut créer un transfert entre "
                    "gestionnaires"
                ),
            )
    destinataire = _valider_gestionnaire_cible(db, body.destinataire_id)
    if destinataire.id == current_user.id:
        raise HTTPException(
            status_code=400, detail="Transfert vers soi-même interdit",
        )
    date_op = _parse_date_operation(body.date)
    montant = _valider_montant_caisse(body.montant, positif=True)
    now = datetime.utcnow()
    mouvement = ComptaCaisseMouvement(
        type=type_norm,
        emetteur_id=current_user.id,
        emetteur_nom=_nom_caisse(current_user),
        emetteur_role=role,
        destinataire_id=destinataire.id,
        destinataire_nom=_nom_caisse(destinataire),
        date=date_op,
        montant=montant,
        num_recu=_texte_optionnel_caisse(body.num_recu, 60),
        motif=_texte_optionnel_caisse(body.motif),
        statut="BROUILLON",
        modifiable_jusqu_a=now + timedelta(days=CAISSE_DELAI_JOURS),
        auteur_id=current_user.id,
        created_at=now,
        updated_at=now,
    )
    try:
        db.add(mouvement)
        db.flush()
        _ajouter_audit_caisse(
            db, CAISSE_AUDIT_TABLE_MOUVEMENT, mouvement.id, "CREATE",
            current_user.id, None, _mouvement_snapshot(mouvement),
        )
        db.commit()
        db.refresh(mouvement)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail=f"Création du mouvement impossible : {exc}",
        )
    return _mouvement_item(
        mouvement, now, _display_user(current_user),
    )


@router.post("/caisse/mouvements/{mouvement_id}/valider")
def valider_mouvement_caisse(
    mouvement_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    mouvement = (
        db.query(ComptaCaisseMouvement)
        .filter(ComptaCaisseMouvement.id == mouvement_id)
        .first()
    )
    if mouvement is None:
        raise HTTPException(status_code=404, detail="Mouvement introuvable")
    _exiger_auteur_ou_admin(mouvement, current_user, role)
    if mouvement.statut != "BROUILLON":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Ce mouvement est déjà {str(mouvement.statut).lower()} : "
                "validation impossible"
            ),
        )
    now = datetime.utcnow()
    ancienne = _mouvement_snapshot(mouvement)
    try:
        mouvement.statut = "VALIDE"
        mouvement.updated_at = now
        db.flush()
        _ajouter_audit_caisse(
            db, CAISSE_AUDIT_TABLE_MOUVEMENT, mouvement.id, "VALIDATE",
            current_user.id, ancienne, _mouvement_snapshot(mouvement),
        )
        db.commit()
        db.refresh(mouvement)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail=f"Validation impossible : {exc}",
        )
    auteur = (
        db.query(User).filter(User.id == mouvement.auteur_id).first()
        if mouvement.auteur_id is not None else None
    )
    return _mouvement_item(mouvement, now, _display_user(auteur))


@router.patch("/caisse/mouvements/{mouvement_id}")
def modifier_mouvement_caisse(
    mouvement_id: int,
    body: CaisseMouvementUpdateBody,
    motif: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    mouvement = (
        db.query(ComptaCaisseMouvement)
        .filter(ComptaCaisseMouvement.id == mouvement_id)
        .first()
    )
    if mouvement is None:
        raise HTTPException(status_code=404, detail="Mouvement introuvable")
    _exiger_auteur_ou_admin(mouvement, current_user, role)
    provided = body.model_dump(exclude_unset=True)
    if not provided:
        raise HTTPException(status_code=400, detail="Aucune modification fournie")
    now = datetime.utcnow()
    override_motif = _motif_override_caisse(
        db, mouvement, current_user, role, motif, now,
    )

    new_type = mouvement.type
    if "type" in provided:
        if provided["type"] is None:
            raise HTTPException(status_code=400, detail="type invalide")
        candidate = str(provided["type"]).strip().upper()
        if candidate not in CAISSE_MOUVEMENT_TYPES:
            raise HTTPException(
                status_code=400,
                detail=(
                    "type invalide : REMISE_SUPERVISEUR ou "
                    "TRANSFERT_GESTIONNAIRE attendu"
                ),
            )
        role_emetteur = str(mouvement.emetteur_role or "").lower()
        if candidate == "REMISE_SUPERVISEUR" and role_emetteur != "superviseur":
            raise HTTPException(
                status_code=400,
                detail="Type incompatible avec l'émetteur du mouvement",
            )
        if candidate == "TRANSFERT_GESTIONNAIRE" and role_emetteur != "gestionnaire":
            raise HTTPException(
                status_code=400,
                detail="Type incompatible avec l'émetteur du mouvement",
            )
        new_type = candidate

    new_dest_id = mouvement.destinataire_id
    new_dest_nom = mouvement.destinataire_nom
    if "destinataire_id" in provided:
        if provided["destinataire_id"] is None:
            raise HTTPException(status_code=400, detail="destinataire_id invalide")
        destinataire = _valider_gestionnaire_cible(
            db, int(provided["destinataire_id"]),
        )
        if destinataire.id == mouvement.emetteur_id:
            raise HTTPException(
                status_code=400, detail="Transfert vers soi-même interdit",
            )
        new_dest_id = destinataire.id
        new_dest_nom = _nom_caisse(destinataire)

    new_date = mouvement.date
    if "date" in provided:
        if provided["date"] is None:
            raise HTTPException(status_code=400, detail="date invalide")
        new_date = _parse_date_operation(provided["date"])

    new_montant = int(mouvement.montant or 0)
    if "montant" in provided:
        if provided["montant"] is None:
            raise HTTPException(status_code=400, detail="montant invalide")
        new_montant = _valider_montant_caisse(
            provided["montant"], positif=True,
        )

    new_num_recu = mouvement.num_recu
    if "num_recu" in provided:
        new_num_recu = _texte_optionnel_caisse(provided["num_recu"], 60)

    new_motif = mouvement.motif
    if "motif" in provided:
        new_motif = _texte_optionnel_caisse(provided["motif"])

    ancienne = _mouvement_snapshot(mouvement)
    try:
        mouvement.type = new_type
        mouvement.destinataire_id = new_dest_id
        mouvement.destinataire_nom = new_dest_nom
        mouvement.date = new_date
        mouvement.montant = new_montant
        mouvement.num_recu = new_num_recu
        mouvement.motif = new_motif
        mouvement.updated_at = now
        db.flush()
        _ajouter_audit_caisse(
            db, CAISSE_AUDIT_TABLE_MOUVEMENT, mouvement.id, "UPDATE",
            current_user.id, ancienne, _mouvement_snapshot(mouvement),
        )
        if override_motif is not None:
            _ajouter_audit_override_caisse(
                db, mouvement, "UPDATE", override_motif,
                current_user, now, ancienne,
            )
        db.commit()
        db.refresh(mouvement)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail=f"Modification du mouvement impossible : {exc}",
        )
    auteur = (
        db.query(User).filter(User.id == mouvement.auteur_id).first()
        if mouvement.auteur_id is not None else None
    )
    return _mouvement_item(mouvement, now, _display_user(auteur))


@router.delete("/caisse/mouvements/{mouvement_id}")
def annuler_mouvement_caisse(
    mouvement_id: int,
    motif: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Annule logiquement le mouvement (statut ANNULEE)."""
    role = _require_scope(current_user)
    mouvement = (
        db.query(ComptaCaisseMouvement)
        .filter(ComptaCaisseMouvement.id == mouvement_id)
        .first()
    )
    if mouvement is None:
        raise HTTPException(status_code=404, detail="Mouvement introuvable")
    _exiger_auteur_ou_admin(mouvement, current_user, role)
    now = datetime.utcnow()
    override_motif = _motif_override_caisse(
        db, mouvement, current_user, role, motif, now,
    )
    ancienne = _mouvement_snapshot(mouvement)
    try:
        mouvement.statut = "ANNULEE"
        mouvement.updated_at = now
        db.flush()
        _ajouter_audit_caisse(
            db, CAISSE_AUDIT_TABLE_MOUVEMENT, mouvement.id, "CANCEL",
            current_user.id, ancienne, _mouvement_snapshot(mouvement),
        )
        if override_motif is not None:
            _ajouter_audit_override_caisse(
                db, mouvement, "CANCEL", override_motif,
                current_user, now, ancienne,
            )
        db.commit()
        db.refresh(mouvement)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail=f"Annulation du mouvement impossible : {exc}",
        )
    auteur = (
        db.query(User).filter(User.id == mouvement.auteur_id).first()
        if mouvement.auteur_id is not None else None
    )
    return _mouvement_item(mouvement, now, _display_user(auteur))


@router.get("/caisse/mouvements")
def lister_mouvements_caisse(
    gestionnaire: Optional[str] = Query(None),
    type: Optional[str] = Query(None),
    statut: Optional[str] = Query(None),
    depuis: Optional[str] = Query(None),
    jusqu_a: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = _require_scope(current_user)
    query = (
        db.query(ComptaCaisseMouvement, User)
        .outerjoin(User, User.id == ComptaCaisseMouvement.auteur_id)
    )
    if role == "superviseur":
        query = query.filter(
            ComptaCaisseMouvement.emetteur_id == current_user.id,
            ComptaCaisseMouvement.type == "REMISE_SUPERVISEUR",
        )
    elif role == "gestionnaire":
        query = query.filter(or_(
            ComptaCaisseMouvement.emetteur_id == current_user.id,
            ComptaCaisseMouvement.destinataire_id == current_user.id,
        ))

    if gestionnaire is not None and str(gestionnaire).strip():
        if role == "gestionnaire":
            if not _param_designe_gestionnaire(gestionnaire, current_user):
                raise HTTPException(
                    status_code=403, detail="Caisse hors de votre périmètre",
                )
        else:
            cible = _resolve_caisse_gestionnaire(
                db, gestionnaire, active_only=False,
            )
            if cible is None:
                raise HTTPException(
                    status_code=404, detail="Gestionnaire introuvable",
                )
            query = query.filter(or_(
                ComptaCaisseMouvement.emetteur_id == cible.id,
                ComptaCaisseMouvement.destinataire_id == cible.id,
            ))

    if type is not None and str(type).strip():
        type_norm = str(type).strip().upper()
        if type_norm not in CAISSE_MOUVEMENT_TYPES:
            raise HTTPException(
                status_code=400,
                detail=(
                    "type invalide : REMISE_SUPERVISEUR ou "
                    "TRANSFERT_GESTIONNAIRE attendu"
                ),
            )
        query = query.filter(ComptaCaisseMouvement.type == type_norm)
    if statut is not None and str(statut).strip():
        statut_norm = str(statut).strip().upper()
        if statut_norm not in CAISSE_MOUVEMENT_STATUTS:
            raise HTTPException(status_code=400, detail="statut invalide")
        query = query.filter(ComptaCaisseMouvement.statut == statut_norm)

    dt_from = _parse_query_date(depuis, end=False)
    dt_to = _parse_query_date(jusqu_a, end=True)
    if dt_from is not None:
        query = query.filter(ComptaCaisseMouvement.date >= dt_from.date())
    if dt_to is not None:
        query = query.filter(ComptaCaisseMouvement.date <= dt_to.date())

    count = query.count()
    rows = (
        query.order_by(
            ComptaCaisseMouvement.date.desc(),
            ComptaCaisseMouvement.created_at.desc(),
            ComptaCaisseMouvement.id.desc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )
    now = datetime.utcnow()
    items = [
        _mouvement_item(mouvement, now, _display_user(auteur))
        for mouvement, auteur in rows
    ]
    return {"count": count, "items": items}
