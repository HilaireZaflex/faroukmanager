"""Routes API Commissions Réseau."""
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, UploadFile, Query
from fastapi.responses import StreamingResponse
from io import BytesIO
from datetime import datetime
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.api.routes.auth import get_current_user, get_pdv_filters
from app.models.user import User
from app.models.commission import PDVType, ReversementStatus
from app.services import commission_service as svc

router = APIRouter(prefix="/commissions", tags=["Commissions"])


@router.get("/periods")
def periods(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return svc.available_periods(db)


@router.get("/dashboard")
def dashboard(
    period_key: str = Query(..., description="ex: 2026-04"),
    pdv_type: Optional[PDVType] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    f = get_pdv_filters(current_user)
    return svc.dashboard(db, period_key, pdv_type,
                         superviseur=f.get('superviseur'),
                         gestionnaire=f.get('gestionnaire'),
                         zone=f.get('zone'))


@router.get("/entries")
def list_entries(
    period_key: str = Query(...),
    pdv_type: Optional[PDVType] = None,
    quartier: Optional[str] = None,
    zone: Optional[str] = None,
    reversement_status: Optional[ReversementStatus] = None,
    gere_reversement: Optional[bool] = None,
    search: Optional[str] = None,
    skip: int = 0, limit: int = 5000,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    f = get_pdv_filters(current_user)
    return svc.list_entries(db, period_key, pdv_type, quartier,
                            zone or f.get('zone'),
                            reversement_status, search, gere_reversement, skip, limit,
                            superviseur=f.get('superviseur'),
                            gestionnaire=f.get('gestionnaire'))


@router.get("/analyse-volume")
def analyse_volume(
    period_key: str = Query(..., description="ex: 2026-11"),
    seuil: float = Query(0.6, description="Seuil de rendement vs moyenne (0.1 → 1.0)"),
    commission_max: float = Query(5000, description="Commission réelle agent maximale (F)"),
    volume_min: float = Query(2000000, description="Volume d'opérations minimum (F)"),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Analyse « Fort volume, faible commission » (commission réelle agent)."""
    f = get_pdv_filters(current_user)
    res = svc.analyse_volume(db, period_key, seuil,
                             superviseur=f.get('superviseur'),
                             gestionnaire=f.get('gestionnaire'),
                             zone=f.get('zone'))
    # On ne garde que les PDV dont la commission réelle agent atteint le seuil
    try:
        plafond = float(commission_max)
    except (TypeError, ValueError):
        plafond = 5000.0
    # On ne garde QUE les PDV dont la commission réelle agent est <= 5 000 F
    try:
        plancher = float(volume_min)
    except (TypeError, ValueError):
        plancher = 2_000_000.0
    # Gros opérateur (volume élevé) mais faible commission réelle agent
    items = [it for it in (res.get('items') or [])
             if (it.get('commission_reelle') or 0) <= plafond
             and (it.get('volume') or 0) >= plancher]
    res['items'] = items
    res['total_pdv'] = len(items)
    res['total_volume'] = sum((it.get('volume') or 0) for it in items)
    res['total_commission'] = sum((it.get('commission_reelle') or 0) for it in items)
    res['commission_max'] = plafond
    res['volume_min'] = plancher
    return res


@router.get("/faible-commission")
def faible_commission(
    period_key: str = Query(..., description="ex: 2026-04"),
    volume_min: float = Query(2000000, description="Volume d'opérations minimum (F)"),
    commission_max: float = Query(5000, description="Commission réelle agent maximale (F)"),
    part_cashout_max: float = Query(20, description="Part des retraits (cash-out) maximale (%)"),
    skip: int = 0,
    limit: int = Query(100, description="Taille de page (max 500)"),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Analyse « 💸 Faible commission » : fort volume, faible commission réelle agent.

    Dépôts (cash-in) / retraits (cash-out) viennent de MonthlyPerformance pour le
    mois de `period_key`. Les PDV retenus sont ceux dont le volume atteint
    `volume_min`, dont la commission réelle agent ne dépasse pas
    `commission_max` et dont la part de cash-out ne dépasse pas
    `part_cashout_max`. Tri par volume décroissant, pagination skip/limit.
    """
    f = get_pdv_filters(current_user)
    return svc.faible_commission(
        db, period_key, volume_min, commission_max, part_cashout_max,
        skip, limit,
        superviseur=f.get('superviseur'),
        gestionnaire=f.get('gestionnaire'),
        zone=f.get('zone'),
    )


@router.get("/evolution")
def evolution(
    n_periods: int = 6,
    pdv_type: Optional[PDVType] = None,
    zone: Optional[str] = None,
    sous_zone: Optional[str] = None,
    quartier: Optional[str] = None,
    superviseur: Optional[str] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    f = get_pdv_filters(current_user)
    return svc.evolution(db, n_periods, pdv_type,
                         superviseur=superviseur or f.get('superviseur'),
                         gestionnaire=f.get('gestionnaire'),
                         zone=zone or f.get('zone'),
                         sous_zone=sous_zone,
                         quartier=quartier)


@router.get("/top-pdvs")
def top_pdvs(
    period_key: str = Query(...),
    n: int = 20,
    pdv_type: Optional[PDVType] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    f = get_pdv_filters(current_user)
    return svc.top_pdvs(db, period_key, n, pdv_type,
                        superviseur=f.get('superviseur'),
                        gestionnaire=f.get('gestionnaire'),
                        zone=f.get('zone'))


@router.post("/import")
def import_xlsx(
    period_key: str = Form(..., description="ex: 2026-04"),
    period_type: str = Form("MONTHLY"),
    col_numero: str = Form("numero_pdv"),
    col_nom: str = Form("pdv_nom"),
    col_type: str = Form("pdv_type"),
    col_brut: str = Form("montant_brut"),
    col_quartier: str = Form("quartier"),
    col_zone: str = Form("zone"),
    col_gestionnaire: str = Form("gestionnaire"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    content = file.file.read()
    col_mapping = {
        "numero_pdv": col_numero, "pdv_nom": col_nom,
        "pdv_type": col_type, "montant_brut": col_brut,
        "quartier": col_quartier, "zone": col_zone,
        "gestionnaire": col_gestionnaire,
    }
    return svc.import_xlsx(db, content, file.filename or "import.xlsx",
                           period_key, period_type, col_mapping, current_user.id)


@router.post("/import-orange")
def import_orange(
    period_key: str = Form(..., description="ex: 2026-04"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import depuis fichier EXPORT Orange (14 colonnes: Numero revendeur, Grade, ..., Commission pdg, Commission revendeur, ...)"""
    content = file.file.read()
    return svc.import_orange_export(db, content, file.filename or "export_orange.xlsx",
                                    period_key, current_user.id)


@router.get("/export.xlsx")
def export(
    period_key: str = Query(...),
    pdv_type: Optional[PDVType] = None,
    db: Session = Depends(get_db), _: User = Depends(get_current_user),
):
    content = svc.export_xlsx(db, period_key, pdv_type)
    fname = f"commissions_{period_key}.xlsx"
    return StreamingResponse(
        BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
