from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from typing import List, Optional
from app.core.database import get_db
from app.models.pdv import PDV, PDVStatut, PDVType
from app.models.performance import MonthlyPerformance
from app.models.user import User, UserRole
from app.schemas.pdv import PDVCreate, PDVUpdate, PDVOut, PDVListOut, PDVStatsResponse
from app.api.routes.auth import get_current_user, require_admin
from app.services.variation_service import (
    index_hebdomadaire,
    index_mensuel,
    variation_perf_hebdomadaire,
    variation_perf_mensuelle,
)
import io

router = APIRouter()


def _prospect_activation_dates(db: Session, pdv_ids: List[int]) -> dict:
    """Dates d'activation issues de la prospection, par PDV (une requête groupée)."""
    from app.models.prospect import Prospect as ProspectModel

    ids = [pdv_id for pdv_id in pdv_ids if pdv_id is not None]
    if not ids:
        return {}
    rows = (
        db.query(ProspectModel.activated_pdv_id, func.max(ProspectModel.activated_at))
        .filter(
            ProspectModel.activated_pdv_id.in_(ids),
            ProspectModel.activated_at.isnot(None),
        )
        .group_by(ProspectModel.activated_pdv_id)
        .all()
    )
    from datetime import datetime as _datetime

    result = {}
    for pdv_id, activated_at in rows:
        if pdv_id is None or activated_at is None:
            continue
        if isinstance(activated_at, str):
            try:
                activated_at = _datetime.fromisoformat(activated_at)
            except ValueError:
                pass
        result[pdv_id] = activated_at.date() if hasattr(activated_at, "date") else activated_at
    return result


# ─── STATS (doit être avant /{pdv_id}) ───────────────────────────────────────
@router.get("/pdvs/stats")
def get_stats(
    zone: str = Query(None, description="Filtrer par zone"),
    type_pdv: str = Query(None, description="Filtrer par type PDV"),
    superviseur: str = Query(None, description="Filtrer par superviseur"),
    teleconseillere: str = Query(None, description="Filtrer par téléconseillère"),
    nouvelle_activation: Optional[bool] = Query(None, description="Filtrer uniquement les PDV activés via prospection"),
    date_debut: Optional[str] = Query(None, description="Date début (YYYY-MM-DD)"),
    date_fin: Optional[str] = Query(None, description="Date fin (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Statistiques du réseau PDV — restreintes au périmètre de l'utilisateur."""
    from sqlalchemy import and_, func
    from app.models.performance import MonthlyPerformance
    from datetime import datetime, timedelta
    from app.api.routes.auth import get_pdv_filters

    query = db.query(PDV).filter(PDV.statut != PDVStatut.DESACTIVE)

    # Périmètre automatique : un superviseur ne compte que SES PDV.
    f_user = get_pdv_filters(current_user)
    if f_user.get('superviseur'):
        query = query.filter(PDV.superviseur == f_user['superviseur'])
    if f_user.get('gestionnaire'):
        query = query.filter(PDV.gestionnaire == f_user['gestionnaire'])
    if f_user.get('zone'):
        query = query.filter(PDV.zone == f_user['zone'])
    if f_user.get('developpeur'):
        query = query.filter(PDV.developpeur == f_user['developpeur'])
    if f_user.get('teleconseillere'):
        query = query.filter(PDV.teleconseillere == f_user['teleconseillere'])
    if zone:
        query = query.filter(PDV.zone == zone)
    if type_pdv:
        from app.models.pdv import PDVType as PT
        try:
            query = query.filter(PDV.type_pdv == PT(type_pdv))
        except: pass
    if superviseur:
        query = query.filter(PDV.superviseur == superviseur)
    if teleconseillere:
        query = query.filter(PDV.teleconseillere.ilike(f"%{teleconseillere}%"))
    if nouvelle_activation:
        from app.models.prospect import Prospect as ProspectModelFilter
        act_q = db.query(ProspectModelFilter.activated_pdv_id).filter(
            ProspectModelFilter.activated_pdv_id.isnot(None)
        )
        # Filtrer par dates si fournies (sur activated_at du prospect)
        if date_debut:
            try:
                act_q = act_q.filter(ProspectModelFilter.activated_at >= datetime.strptime(date_debut, '%Y-%m-%d'))
            except: pass
        if date_fin:
            try:
                act_q = act_q.filter(ProspectModelFilter.activated_at < datetime.strptime(date_fin, '%Y-%m-%d') + timedelta(days=1))
            except: pass
        activated_ids = act_q.subquery()
        query = query.filter(PDV.id.in_(activated_ids))
    pdvs = query.all()

    total = len([p for p in pdvs if p.statut != PDVStatut.DESACTIVE])
    actifs = 0  # recalculé juste après, à partir des inactifs (cohérence des KPI)
    en_recuperation = len([p for p in pdvs if p.statut == PDVStatut.RECUPERATION])
    nouvelles_creations = len([p for p in pdvs if p.nouvelle_creation])
    
    # Nouvelles activations = nombre de PDV uniques liés à un prospect activé
    from app.models.prospect import Prospect as ProspectModel
    try:
        pdv_ids_set = {p.id for p in pdvs}
        activated_pdv_ids = db.query(ProspectModel.activated_pdv_id).filter(
            ProspectModel.activated_pdv_id.isnot(None)
        ).distinct().all()
        nouvelles_activations = len([r[0] for r in activated_pdv_ids if r[0] in pdv_ids_set])
    except Exception:
        nouvelles_activations = 0
    
    # Inactifs
    if nouvelle_activation:
        # Pour ACTIVATIONS: inactifs par statut PDV
        inactifs = len([p for p in pdvs if p.statut == PDVStatut.INACTIF])
    else:
        # Pour OMY/KAABU/NAFAMA: inactifs = sans opérations lors du dernier mois
        last_period = db.query(MonthlyPerformance.annee, MonthlyPerformance.mois).order_by(
            MonthlyPerformance.annee.desc(), MonthlyPerformance.mois.desc()
        ).first()
        if last_period:
            pdv_ids = [p.id for p in pdvs]
            inactifs = db.query(func.count(MonthlyPerformance.id)).filter(
                MonthlyPerformance.annee == last_period[0],
                MonthlyPerformance.mois == last_period[1],
                MonthlyPerformance.est_actif == False,
                MonthlyPerformance.pdv_id.in_(pdv_ids)
            ).scalar() or 0
        else:
            inactifs = 0

    # Dernière période disponible
    latest = db.query(MonthlyPerformance.annee, MonthlyPerformance.mois).distinct().order_by(
        MonthlyPerformance.annee.desc(), MonthlyPerformance.mois.desc()
    ).first()

    ca_total = 0
    ca_moyen = 0
    if latest:
        perfs = db.query(MonthlyPerformance).filter(
            and_(MonthlyPerformance.annee == latest[0], MonthlyPerformance.mois == latest[1])
        ).all()
        ca_total = sum(p.ca for p in perfs)
        ca_moyen = ca_total / len(perfs) if perfs else 0

    pdvs_par_type = {}
    pdvs_par_zone = {}
    pdvs_par_superviseur = {}
    for pdv in pdvs:
        if pdv.statut != PDVStatut.DESACTIVE:
            type_key = pdv.type_pdv.value if pdv.type_pdv else 'NEANT'
            pdvs_par_type[type_key] = pdvs_par_type.get(type_key, 0) + 1
            if pdv.zone:
                pdvs_par_zone[pdv.zone] = pdvs_par_zone.get(pdv.zone, 0) + 1
            if pdv.superviseur:
                pdvs_par_superviseur[pdv.superviseur] = pdvs_par_superviseur.get(pdv.superviseur, 0) + 1

    # Un PDV est « actif » s'il a eu au moins une opération le dernier mois.
    # On le déduit des inactifs pour que actifs + inactifs = total, toujours.
    actifs = max(0, total - inactifs)

    return {
        "total_pdvs": total,
        "actifs": actifs,
        "inactifs": inactifs,
        "en_recuperation": en_recuperation,
        "nouvelles_creations": nouvelles_creations,
        "nouvelles_activations": nouvelles_activations,
        "ca_total": ca_total,
        "ca_moyen": ca_moyen,
        "pdvs_par_type": pdvs_par_type,
        "pdvs_par_zone": pdvs_par_zone,
        "pdvs_par_superviseur": pdvs_par_superviseur,
        "taux_activite": round(actifs / total * 100, 1) if total else 0,
    }


# ─── EXPORT Excel (doit être avant /{pdv_id}) ────────────────────────────────
@router.get("/pdvs/export")
def export_pdvs(
    db: Session = Depends(get_db),
    zone: Optional[str] = None,
    superviseur: Optional[str] = None,
    statut: Optional[str] = None,
    type_pdv: Optional[str] = None,
):
    """Export PDVs en Excel — M1 / M12 du CDC"""
    import pandas as pd

    query = db.query(PDV).filter(PDV.statut != PDVStatut.DESACTIVE)
    if zone:
        query = query.filter(PDV.zone == zone)
    if superviseur:
        query = query.filter(PDV.superviseur.ilike(f"%{superviseur}%"))
    if statut:
        query = query.filter(PDV.statut == statut)
    if type_pdv:
        query = query.filter(PDV.type_pdv == type_pdv)

    pdvs = query.all()
    activation_dates = _prospect_activation_dates(db, [p.id for p in pdvs])

    data = [{
        "Numéro PDV": p.numero_pdv,
        "Nom": p.nom,
        "Type": p.type_pdv.value,
        "Statut": p.statut.value,
        "Date d'activation": activation_dates[p.id].strftime('%Y-%m-%d') if activation_dates.get(p.id) else "",
        "Zone": p.zone or "",
        "Sous-zone": p.sous_zone or "",
        "Quartier": p.quartier or "",
        "Commune": p.commune or "",
        "Superviseur": p.superviseur or "",
        "Gestionnaire": p.gestionnaire or "",
        "Téléconseillère": p.teleconseillere or "",
        "Téléphone": p.telephone or "",
        "Nom Gérant": p.nom_gerant or "",
        "Numéro Personnel": p.numero_personnel or "",
        "Health Score": round(p.health_score or 0, 1),
        "Segment": p.segment or "",
        "Médaille": p.medaille.value if p.medaille else "",
        "SIM Coupée": "Oui" if p.sim_coupee else "Non",
        "Numéro Flotte": "Oui" if p.numero_flotte else "Non",
        "Nouvelle Attribution": "Oui" if p.nouvelle_creation else "Non",
        "Latitude": p.latitude or "",
        "Longitude": p.longitude or "",
        "Notes": p.notes or "",
    } for p in pdvs]

    df = pd.DataFrame(data)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='PDVs')
        # Mise en forme basique
        ws = writer.sheets['PDVs']
        from openpyxl.styles import Font
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for col in ws.columns:
            max_len = max(len(str(cell.value or "")) for cell in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)
    output.seek(0)

    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=pdvs_export_{zone or 'reseau'}.xlsx"}
    )


# ─── IMPORT Excel/CSV ────────────────────────────────────────────────────────
@router.post("/pdvs/import")
def import_pdvs(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    file: UploadFile = File(None),
):
    """Import PDVs depuis un fichier Excel ou CSV — M12 du CDC"""
    if str(current_user.role).lower().replace('userrole.', '') not in ['admin', 'manager']:
        raise HTTPException(status_code=403, detail="Accès réservé aux administrateurs")
    if not file:
        raise HTTPException(status_code=422, detail="Fichier requis")

    import pandas as pd
    contents = file.file.read()
    try:
        if file.filename.endswith('.csv'):
            df = pd.read_csv(io.BytesIO(contents), encoding='utf-8-sig')
        else:
            df = pd.read_excel(io.BytesIO(contents))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Fichier invalide: {str(e)}")

    # Normalise les colonnes
    df.columns = [c.strip().lower().replace(' ', '_').replace('é', 'e').replace('è', 'e')
                  .replace('ê', 'e').replace('à', 'a').replace('ô', 'o') for c in df.columns]

    col_map = {
        'numero_pdv': ['numero_pdv', 'num_pdv', 'numero', 'id_pdv', 'pdv'],
        'nom': ['nom', 'name', 'nom_pdv', 'prenom_et_nom'],
        'zone': ['zone'],
        'sous_zone': ['sous_zone', 'sous-zone', 'sous_zone'],
        'quartier': ['quartier', 'localite'],
        'commune': ['commune'],
        'superviseur': ['superviseur', 'sup'],
        'gestionnaire': ['gestionnaire', 'gestionnaires', 'gest'],
        'teleconseillere': ['teleconseillere', 'teleconseilliere', 'tc', 'tele'],
        'developpeur': ['developpeur', 'dev'],
        'type_pdv': ['type_pdv', 'type'],
        'telephone': ['telephone', 'tel', 'phone'],
        'nom_gerant': ['nom_gerant', 'gerant', 'prenom_et_nom'],
        'numero_personnel': ['numero_personnel', 'num_pers', 'n°_personnel'],
        'adresse': ['adresse', 'adresse_pdv'],
        'notes': ['notes', 'commentaire', 'commentaires'],
        'date_mise_a_jour': ['date_mise_a_jour', 'date_de_la_mise_a_jour'],
        'date_activation': ['date_activation', "date_d'activation"],
        'single_wallet': ['single_wallet', 'single_walet'],
        'latitude': ['latitude', 'lat'],
        'longitude': ['longitude', 'lon', 'lng'],
    }

    def get_col(df, aliases):
        for alias in aliases:
            if alias in df.columns:
                return alias
        return None

    created, updated, errors = 0, 0, []
    valid_types = {t.value: t for t in PDVType}

    for idx, row in df.iterrows():
        try:
            num_pdv_col = get_col(df, col_map['numero_pdv'])
            nom_col = get_col(df, col_map['nom'])
            if not num_pdv_col or not nom_col:
                errors.append(f"Ligne {idx+2}: colonnes obligatoires manquantes (numero_pdv, nom)")
                continue

            numero_pdv = str(row.get(num_pdv_col, '')).strip()
            nom = str(row.get(nom_col, '')).strip()
            # Ignorer lignes vides, NaN, ou erreurs Excel (#VALUE!, #REF!, #N/A, TOTAL, etc.)
            SKIP_VALUES = {'nan', '', '#value!', '#ref!', '#n/a', '#num!', '#div/0!', 'total', 'totaux'}
            if not numero_pdv or numero_pdv.lower() in SKIP_VALUES or nom.lower() in SKIP_VALUES:
                continue

            type_raw = str(row.get(get_col(df, col_map['type_pdv']) or '', 'RS')).strip().upper()
            type_pdv = valid_types.get(type_raw, PDVType.RS)

            # Helper pour lire une valeur depuis le row via le col_map
            def get_val(field):
                c = get_col(df, col_map.get(field, []))
                if not c:
                    return None
                v = str(row.get(c, '') or '').strip()
                return v if v and v != 'nan' else None

            existing = db.query(PDV).filter(PDV.numero_pdv == numero_pdv).first()
            if existing:
                # UPDATE: mettre à jour tous les champs autorisés
                existing.nom = nom
                existing.type_pdv = type_pdv
                for field in ['zone', 'sous_zone', 'quartier', 'commune', 'superviseur',
                              'gestionnaire', 'teleconseillere', 'developpeur', 'telephone',
                              'nom_gerant', 'numero_personnel', 'adresse', 'notes', 'date_mise_a_jour']:
                    val = get_val(field)
                    if val:
                        setattr(existing, field, val)
                updated += 1
            else:
                pdv = PDV(
                    numero_pdv=numero_pdv, nom=nom, type_pdv=type_pdv,
                    zone=get_val('zone'),
                    sous_zone=get_val('sous_zone'),
                    quartier=get_val('quartier'),
                    commune=get_val('commune'),
                    superviseur=get_val('superviseur'),
                    gestionnaire=get_val('gestionnaire'),
                    teleconseillere=get_val('teleconseillere'),
                    developpeur=get_val('developpeur'),
                    telephone=get_val('telephone'),
                    nom_gerant=get_val('nom_gerant'),
                    numero_personnel=get_val('numero_personnel'),
                    adresse=get_val('adresse'),
                    notes=get_val('notes'),
                    statut=PDVStatut.ACTIF,
                    health_score=50.0,
                )
                db.add(pdv)
                created += 1
        except Exception as e:
            errors.append(f"Ligne {idx+2}: {str(e)}")

    db.commit()
    return {
        "success": True,
        "created": created,
        "updated": updated,
        "errors": errors[:10],
        "total_processed": created + updated,
        "message": f"✅ {created} PDVs créés, {updated} mis à jour, {len(errors)} erreurs"
    }


# ─── LISTE PDVs avec filtres ──────────────────────────────────────────────────
@router.post("/pdvs/import-exclusions")
def import_exclusions(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    file: UploadFile = File(None),
):
    """
    Import du fichier A EXCLURE.xlsx :
    - Colonne 0 : PDVs Activation < 1 mois → date_activation = aujourd'hui - 15 jours
    - Colonne 4 : Nouvelles Attributions   → nouvelle_creation = True + date_activation = date attribution
    """
    if str(current_user.role).lower().replace('userrole.', '') not in ['admin', 'manager']:
        raise HTTPException(status_code=403, detail="Accès réservé aux administrateurs")
    if not file:
        raise HTTPException(status_code=422, detail="Fichier requis")

    import openpyxl
    from datetime import timedelta, datetime
    contents = file.file.read()

    try:
        wb = openpyxl.load_workbook(io.BytesIO(contents), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Fichier invalide: {str(e)}")

    activation_pdvs = {}   # num -> date (ou None)
    attribution_pdvs = {}  # num -> date attribution

    for row in rows[2:]:  # sauter 2 lignes d'entête
        # Colonne 0 : Activation < 1 mois
        v0 = row[0] if len(row) > 0 else None
        if v0:
            try:
                num = str(int(float(str(v0).strip())))
                activation_pdvs[num] = None
            except: pass

        # Colonne 4 : Nouvelles Attributions, Colonne 6 : DATE D'ATTRIBUTION
        v4 = row[4] if len(row) > 4 else None
        v6 = row[6] if len(row) > 6 else None
        if v4:
            try:
                num = str(int(float(str(v4).strip())))
                date_attr = v6 if isinstance(v6, datetime) else None
                attribution_pdvs[num] = date_attr
            except: pass

    maj_activ = 0
    maj_attr = 0
    non_trouves = []

    # Marquer activation récente : date_activation = aujourd'hui - 15 jours
    date_recente = datetime.now() - timedelta(days=15)
    for num, _ in activation_pdvs.items():
        pdv = db.query(PDV).filter(PDV.numero_pdv == num).first()
        if pdv:
            pdv.date_activation = date_recente
            pdv.nouvelle_creation = False
            pdv.updated_at = datetime.utcnow()
            maj_activ += 1
        else:
            non_trouves.append(num)

    # Marquer nouvelles attributions
    for num, date_attr in attribution_pdvs.items():
        pdv = db.query(PDV).filter(PDV.numero_pdv == num).first()
        if pdv:
            pdv.nouvelle_creation = True
            if date_attr:
                pdv.date_activation = date_attr
            elif not pdv.date_activation:
                pdv.date_activation = date_recente
            pdv.updated_at = datetime.utcnow()
            maj_attr += 1
        else:
            if num not in non_trouves:
                non_trouves.append(num)

    db.commit()

    return {
        "message": "Import exclusions terminé",
        "activation_recente_mis_a_jour": maj_activ,
        "nouvelle_attribution_mis_a_jour": maj_attr,
        "non_trouves": len(non_trouves),
        "total_exclusions": maj_activ + maj_attr,
    }


@router.get("/pdvs/{pdv_id}/history")
def get_pdv_history(pdv_id: int, db: Session = Depends(get_db), current_user = Depends(get_current_user)):
    """Retourne l'historique complet des modifications d'un PDV."""
    from app.models.pdv_history import PDVHistory
    history = db.query(PDVHistory).filter(
        PDVHistory.pdv_id == pdv_id
    ).order_by(PDVHistory.created_at.desc()).all()
    result = []
    for h in history:
        result.append({
            "id": h.id,
            "event_type": h.event_type,
            "created_at": h.created_at.isoformat() if h.created_at else None,
            "created_by": h.created_by,
            "prospect_reference": h.prospect_reference,
            "prospect_id": h.prospect_id,
            # Ancien gérant
            "ancien": {
                "nom_gerant": h.ancien_nom_gerant,
                "telephone": h.ancien_telephone,
                "superviseur": h.ancien_superviseur,
                "gestionnaire": h.ancien_gestionnaire,
                "teleconseillere": h.ancien_teleconseillere,
                "developpeur": h.ancien_developpeur,
                "zone": h.ancien_zone,
                "sous_zone": h.ancien_sous_zone,
                "quartier": h.ancien_quartier,
                "adresse": h.ancien_adresse,
                "statut": h.ancien_statut,
                "type_pdv": h.ancien_type_pdv,
                "date_activation": h.ancien_date_activation.isoformat() if h.ancien_date_activation else None,
            },
            # Nouveau gérant
            "nouveau": {
                "nom_gerant": h.nouveau_nom_gerant,
                "telephone": h.nouveau_telephone,
                "superviseur": h.nouveau_superviseur,
                "gestionnaire": h.nouveau_gestionnaire,
                "teleconseillere": h.nouveau_teleconseillere,
                "developpeur": h.nouveau_developpeur,
                "zone": h.nouveau_zone,
                "sous_zone": h.nouveau_sous_zone,
                "quartier": h.nouveau_quartier,
                "adresse": h.nouveau_adresse,
                "type_pdv": h.nouveau_type_pdv,
            },
            "workflow_steps": h.workflow_steps or [],
            "comment": h.comment,
        })
    return result

@router.get("/pdvs/zones")
def get_zones(db: Session = Depends(get_db)):
    """Liste des zones distinctes du réseau"""
    zones = sorted(set(r[0] for r in db.query(PDV.zone).filter(PDV.zone != None, PDV.zone != '').distinct().all()))
    return zones

@router.get("/pdvs/sous-zones")
def get_sous_zones(zone: Optional[str] = Query(None), db: Session = Depends(get_db)):
    """Liste des sous-zones, filtrée par zone si précisée"""
    q = db.query(PDV.sous_zone).filter(PDV.sous_zone != None, PDV.sous_zone != '')
    if zone:
        q = q.filter(PDV.zone == zone)
    sous_zones = sorted(set(r[0] for r in q.distinct().all()))
    return sous_zones

@router.get("/pdvs", response_model=List[PDVListOut])
def list_pdvs(
    db: Session = Depends(get_db),
    zone: Optional[str] = Query(None),
    superviseur: Optional[str] = Query(None),
    gestionnaire: Optional[str] = Query(None),
    teleconseillere: Optional[str] = Query(None),
    type_pdv: Optional[str] = Query(None),
    statut: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    quartier: Optional[str] = Query(None),
    nouvelle_activation: Optional[bool] = Query(None),
    inactif_performance: Optional[bool] = Query(None),
    actif_performance: Optional[bool] = Query(None),
    date_debut: Optional[str] = Query(None),
    date_fin: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=10000),
    current_user: User = Depends(get_current_user)
):
    """Liste des PDVs avec filtres complets — M1 du CDC"""
    from app.api.routes.auth import get_pdv_filters
    user_filters = get_pdv_filters(current_user)

    query = db.query(PDV).filter(PDV.statut != PDVStatut.DESACTIVE)

    # ── Filtre automatique selon le rôle de l'utilisateur ──
    if 'superviseur' in user_filters:
        query = query.filter(PDV.superviseur.ilike(f"%{user_filters['superviseur']}%"))
    if 'gestionnaire' in user_filters:
        query = query.filter(PDV.gestionnaire.ilike(f"%{user_filters['gestionnaire']}%"))
    if 'zone' in user_filters:
        query = query.filter(PDV.zone == user_filters['zone'])

    # ── Filtres manuels (si pas déjà fixés par le rôle) ──
    if zone and 'zone' not in user_filters:
        query = query.filter(PDV.zone == zone)
    if quartier:
        # Comparaison insensible à la casse et aux espaces (valeurs du référentiel)
        query = query.filter(func.trim(func.lower(PDV.quartier)) == quartier.strip().lower())
    if superviseur and 'superviseur' not in user_filters:
        query = query.filter(PDV.superviseur.ilike(f"%{superviseur}%"))
    if gestionnaire and 'gestionnaire' not in user_filters:
        query = query.filter(PDV.gestionnaire.ilike(f"%{gestionnaire}%"))
    if teleconseillere:
        query = query.filter(PDV.teleconseillere.ilike(f"%{teleconseillere}%"))
    if type_pdv:
        query = query.filter(PDV.type_pdv == type_pdv)
    if statut:
        try:
            query = query.filter(PDV.statut == PDVStatut(statut))
        except (ValueError, KeyError):
            query = query.filter(PDV.statut == statut)
    if search:
        query = query.filter(
            or_(
                PDV.nom.ilike(f"%{search}%"),
                PDV.numero_pdv.ilike(f"%{search}%"),
                PDV.numero_personnel.ilike(f"%{search}%"),
                PDV.superviseur.ilike(f"%{search}%"),
                PDV.quartier.ilike(f"%{search}%"),
            )
        )
    if inactif_performance:
        from app.models.performance import MonthlyPerformance as MP
        last_p = db.query(MP.annee, MP.mois).order_by(MP.annee.desc(), MP.mois.desc()).first()
        if last_p:
            inactif_pdv_ids = db.query(MP.pdv_id).filter(
                MP.annee == last_p[0], MP.mois == last_p[1], MP.est_actif == False
            ).subquery()
            query = query.filter(PDV.id.in_(inactif_pdv_ids))
        else:
            query = query.filter(PDV.id == -1)  # aucun résultat

    if actif_performance:
        from app.models.performance import MonthlyPerformance as MP2
        last_pa = db.query(MP2.annee, MP2.mois).order_by(MP2.annee.desc(), MP2.mois.desc()).first()
        if last_pa:
            inactifs_ids = db.query(MP2.pdv_id).filter(
                MP2.annee == last_pa[0], MP2.mois == last_pa[1], MP2.est_actif == False
            ).subquery()
            query = query.filter(~PDV.id.in_(inactifs_ids))
        else:
            query = query.filter(PDV.id == -1)

    if nouvelle_activation:
        from app.models.prospect import Prospect as ProspectModel
        from datetime import datetime, timedelta
        act_q = db.query(ProspectModel.activated_pdv_id).filter(
            ProspectModel.activated_pdv_id.isnot(None)
        )
        if date_debut:
            try: act_q = act_q.filter(ProspectModel.activated_at >= datetime.strptime(date_debut, '%Y-%m-%d'))
            except: pass
        if date_fin:
            try: act_q = act_q.filter(ProspectModel.activated_at < datetime.strptime(date_fin, '%Y-%m-%d') + timedelta(days=1))
            except: pass
        activated_pdv_ids = act_q.subquery()
        query = query.filter(PDV.id.in_(activated_pdv_ids))

    from sqlalchemy import case
    pdvs = query.order_by(
        case(
            (PDV.statut == 'ACTIF', 0),
            (PDV.statut == 'RECUPERATION', 1),
            (PDV.statut == 'INACTIF', 2),
            else_=3
        ),
        case((PDV.zone == None, 1), else_=0),
        PDV.zone,
        PDV.nom
    ).offset(skip).limit(limit).all()
    activation_dates = _prospect_activation_dates(db, [p.id for p in pdvs])
    result = []
    for pdv in pdvs:
        item = PDVOut.from_orm(pdv).dict()
        # La date d'activation exposée par la liste vient de la prospection.
        item["date_activation_pdv"] = item.get("date_activation")
        activation_date = activation_dates.get(pdv.id)
        item["date_activation"] = activation_date.isoformat() if activation_date else None
        result.append(PDVListOut(**item))
    return result


# ─── CRUD PDV ────────────────────────────────────────────────────────────────
@router.post("/pdvs", response_model=PDVOut, status_code=status.HTTP_201_CREATED)
def create_new_pdv(
    pdv_data: PDVCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Créer un nouveau PDV — M1"""
    existing = db.query(PDV).filter(PDV.numero_pdv == pdv_data.numero_pdv).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"PDV {pdv_data.numero_pdv} existe déjà")
    from app.services.pdv_service import create_pdv
    pdv = create_pdv(db, pdv_data)
    return PDVOut.from_orm(pdv)


@router.get("/pdvs/{pdv_id}")
def get_pdv_detail(pdv_id: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    """Fiche complète d'un PDV avec historique — M9 (accès authentifié requis)"""
    pdv = db.query(PDV).filter(PDV.id == pdv_id).first()
    if not pdv:
        raise HTTPException(status_code=404, detail="PDV non trouvé")

    # Historique mensuel (12 derniers mois)
    monthly = db.query(MonthlyPerformance).filter(
        MonthlyPerformance.pdv_id == pdv_id
    ).order_by(MonthlyPerformance.annee.desc(), MonthlyPerformance.mois.desc()).limit(12).all()

    from app.models.performance import WeeklyPerformance
    # Historique hebdomadaire (8 dernières semaines)
    weekly = db.query(WeeklyPerformance).filter(
        WeeklyPerformance.pdv_id == pdv_id
    ).order_by(WeeklyPerformance.annee.desc(), WeeklyPerformance.semaine.desc()).limit(8).all()

    from app.models.action import TerrainAction
    actions = db.query(TerrainAction).filter(
        TerrainAction.pdv_id == pdv_id
    ).order_by(TerrainAction.date_action.desc()).limit(20).all()

    # Index des périodes (indicateur, annee, mois/semaine) → performance.
    # Ils couvrent TOUT l'historique du PDV (pas seulement les lignes affichées)
    # afin de pouvoir comparer chaque ligne à sa période précédente : la colonne
    # `taux_variation` stockée n'est pas fiable (souvent restée à 0.0), on la
    # recalcule ici : (ca_actuel - ca_precedent) / ca_precedent * 100.
    monthly_index = index_mensuel(db.query(MonthlyPerformance).filter(
        MonthlyPerformance.pdv_id == pdv_id
    ).all())
    weekly_index = index_hebdomadaire(db.query(WeeklyPerformance).filter(
        WeeklyPerformance.pdv_id == pdv_id
    ).all())

    pdv_dict = PDVOut.from_orm(pdv).dict()
    pdv_dict["historique_mensuel"] = [{
        "annee": p.annee, "mois": p.mois, "ca": p.ca,
        "nb_operations": p.nb_operations, "est_actif": p.est_actif,
        "taux_variation": variation_perf_mensuelle(p, monthly_index),
        "nb_depots": p.nb_depots, "montant_depots": p.montant_depots,
        "nb_retraits": p.nb_retraits, "montant_retraits": p.montant_retraits,
    } for p in monthly]
    pdv_dict["historique_hebdo"] = [{
        "annee": p.annee, "semaine": p.semaine, "ca": p.ca,
        "nb_operations": p.nb_operations, "est_actif": p.est_actif,
        "taux_variation": variation_perf_hebdomadaire(p, weekly_index),
    } for p in weekly]
    pdv_dict["actions_terrain"] = [{
        "id": a.id, "type_action": a.type_action.value,
        "resultat": a.resultat.value, "notes": a.notes,
        "date_action": a.date_action.isoformat() if a.date_action else None,
    } for a in actions]

    return pdv_dict


@router.put("/pdvs/{pdv_id}", response_model=PDVOut)
def update_pdv(
    pdv_id: int,
    pdv_data: PDVUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Modifier un PDV — M1"""
    pdv = db.query(PDV).filter(PDV.id == pdv_id).first()
    if not pdv:
        raise HTTPException(status_code=404, detail="PDV non trouvé")
    update_data = pdv_data.dict(exclude_unset=True)
    for k, v in update_data.items():
        try:
            setattr(pdv, k, v)
        except Exception:
            pass  # ignorer les champs inconnus
    try:
        pdv.updated_at = datetime.utcnow()
    except Exception:
        pass
    try:
        db.commit()
        db.refresh(pdv)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Erreur base de données : {str(e)}")
    return PDVOut.from_orm(pdv)


@router.delete("/pdvs/{pdv_id}", status_code=204)
def deactivate_pdv(
    pdv_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Désactiver un PDV sans supprimer l'historique — M1"""
    if str(current_user.role).lower().replace('userrole.', '') not in ['admin', 'manager']:
        raise HTTPException(status_code=403, detail="Accès insuffisant")
    pdv = db.query(PDV).filter(PDV.id == pdv_id).first()
    if not pdv:
        raise HTTPException(status_code=404, detail="PDV non trouvé")
    pdv.statut = PDVStatut.DESACTIVE
    db.commit()
    return None
