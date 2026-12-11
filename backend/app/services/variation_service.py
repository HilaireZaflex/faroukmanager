"""Calcul des taux de variation de performance PDV (mensuel et hebdomadaire).

Contexte
--------
Les colonnes ``MonthlyPerformance.taux_variation`` et
``WeeklyPerformance.taux_variation`` ne sont pas toujours renseignées par les
imports : selon le chemin d'import utilisé elles restent à leur valeur par
défaut ``0.0`` (ou NULL). Les écrans qui affichaient cette colonne telle quelle
montraient donc « 0 » partout, alors que les CA nécessaires au calcul sont bien
présents en base.

Solution : recalculer la variation à la lecture, à partir des CA réels de la
période courante et de la période précédente, et n'utiliser la colonne stockée
qu'en dernier recours.

Règle unique (identique partout)
--------------------------------
    taux = (ca_actuel - ca_precedent) / ca_precedent * 100
    arrondi à 1 décimale, ``None`` si le CA précédent est absent ou nul.

Le CA de référence d'une performance est ``montant_transaction`` (alias de
l'ancien ``ca``), sinon ``ca``, sinon ``montant_depots + montant_retraits``.
"""

from typing import Dict, Optional

from app.models.performance import MonthlyPerformance, WeeklyPerformance


# ─────────────────────────────────────────────────────────────────────────────
# Primitives
# ─────────────────────────────────────────────────────────────────────────────
def perf_ca(perf) -> float:
    """CA de référence d'une performance (0.0 si la performance est absente)."""
    if perf is None:
        return 0.0
    montant_transaction = getattr(perf, 'montant_transaction', None)
    if montant_transaction:
        return float(montant_transaction)
    ca = getattr(perf, 'ca', None)
    if ca:
        return float(ca)
    return float(
        (getattr(perf, 'montant_depots', None) or 0.0)
        + (getattr(perf, 'montant_retraits', None) or 0.0)
    )


def taux_variation(ca_actuel, ca_precedent) -> Optional[float]:
    """(actuel - précédent) / précédent × 100, arrondi 1 décimale.

    ``None`` si le CA précédent est absent ou nul : on ne peut pas calculer de
    variation, et afficher 0 serait faux.
    """
    try:
        actuel = float(ca_actuel or 0.0)
        precedent = float(ca_precedent or 0.0)
    except (TypeError, ValueError):
        return None
    if precedent <= 0:
        return None
    return round((actuel - precedent) / precedent * 100, 1)


def mois_precedent(annee: int, mois: int):
    """(annee, mois) de la période mensuelle précédente (janvier → décembre N-1)."""
    if mois == 1:
        return annee - 1, 12
    return annee, mois - 1


def normaliser_semaine(semaine) -> Optional[int]:
    """Renvoie le numéro de semaine sous forme d'entier.

    Les tables KAABU stockent ``semaine`` sous forme de chaîne (``"S44"``) alors
    que ``WeeklyPerformance.semaine`` est un entier : on accepte donc les deux
    formats (``"S44"``, ``"44"``, ``44``).
    """
    if semaine is None:
        return None
    if isinstance(semaine, bool):
        return None
    if isinstance(semaine, int):
        return semaine
    try:
        texte = str(semaine).strip().upper()
        if texte.startswith('S'):
            texte = texte[1:]
        return int(float(texte))
    except (TypeError, ValueError):
        return None


def semaine_precedente(annee: int, semaine) -> Optional[tuple]:
    """(annee, semaine) de la semaine ISO précédente (semaine 1 → 52 de N-1)."""
    numero = normaliser_semaine(semaine)
    if numero is None:
        return None
    if numero <= 1:
        return annee - 1, 52
    return annee, numero - 1


def avec_fallback(calcule: Optional[float], perf) -> Optional[float]:
    """Variation calculée, sinon colonne stockée — jamais 0 par défaut.

    La colonne ``taux_variation`` est historiquement restée à 0.0 : on la
    considère comme absente quand elle vaut 0, pour ne pas réafficher un faux
    « 0 % » alors que la donnée n'a jamais été calculée.
    """
    if calcule is not None:
        return calcule
    stocke = getattr(perf, 'taux_variation', None) if perf is not None else None
    return stocke if stocke else None


# ─────────────────────────────────────────────────────────────────────────────
# Variations d'une période pour tout le réseau : {pdv_id: taux}
# ─────────────────────────────────────────────────────────────────────────────
def variations_mensuelles(db, annee: int, mois: int, indicateur: Optional[str] = None) -> Dict[int, Optional[float]]:
    """{pdv_id: taux_variation} du mois (annee, mois) vs le mois précédent."""
    prev_annee, prev_mois = mois_precedent(annee, mois)

    q_actuel = db.query(MonthlyPerformance).filter(
        MonthlyPerformance.annee == annee,
        MonthlyPerformance.mois == mois,
    )
    q_precedent = db.query(MonthlyPerformance).filter(
        MonthlyPerformance.annee == prev_annee,
        MonthlyPerformance.mois == prev_mois,
    )
    if indicateur:
        q_actuel = q_actuel.filter(MonthlyPerformance.indicateur == indicateur)
        q_precedent = q_precedent.filter(MonthlyPerformance.indicateur == indicateur)

    ca_precedent = {p.pdv_id: perf_ca(p) for p in q_precedent.all()}
    return {
        p.pdv_id: taux_variation(perf_ca(p), ca_precedent.get(p.pdv_id))
        for p in q_actuel.all()
    }


def variations_hebdomadaires(db, annee: int, semaine, indicateur: Optional[str] = None) -> Dict[int, Optional[float]]:
    """{pdv_id: taux_variation} de la semaine vs la semaine ISO précédente."""
    precedente = semaine_precedente(annee, semaine)
    if precedente is None:
        return {}
    prev_annee, prev_semaine = precedente

    q_actuel = db.query(WeeklyPerformance).filter(
        WeeklyPerformance.annee == annee,
        WeeklyPerformance.semaine == normaliser_semaine(semaine),
    )
    q_precedent = db.query(WeeklyPerformance).filter(
        WeeklyPerformance.annee == prev_annee,
        WeeklyPerformance.semaine == prev_semaine,
    )
    if indicateur:
        q_actuel = q_actuel.filter(WeeklyPerformance.indicateur == indicateur)
        q_precedent = q_precedent.filter(WeeklyPerformance.indicateur == indicateur)

    ca_precedent = {p.pdv_id: perf_ca(p) for p in q_precedent.all()}
    return {
        p.pdv_id: taux_variation(perf_ca(p), ca_precedent.get(p.pdv_id))
        for p in q_actuel.all()
    }


# ─────────────────────────────────────────────────────────────────────────────
# Variation d'une performance isolée (fiches PDV, historiques)
# ─────────────────────────────────────────────────────────────────────────────
def index_mensuel(performances) -> Dict[tuple, object]:
    """Index {(indicateur, annee, mois): performance} pour retrouver le mois précédent."""
    return {
        (getattr(p, 'indicateur', None), p.annee, p.mois): p
        for p in performances
    }


def index_hebdomadaire(performances) -> Dict[tuple, object]:
    """Index {(indicateur, annee, semaine): performance} pour retrouver la semaine précédente."""
    return {
        (getattr(p, 'indicateur', None), p.annee, p.semaine): p
        for p in performances
    }


def variation_mensuelle(perf, index: Dict[tuple, object]) -> Optional[float]:
    """Variation d'une performance mensuelle vs le mois précédent (calculée)."""
    if perf is None:
        return None
    prev_annee, prev_mois = mois_precedent(perf.annee, perf.mois)
    precedent = index.get((getattr(perf, 'indicateur', None), prev_annee, prev_mois))
    return taux_variation(perf_ca(perf), perf_ca(precedent) if precedent is not None else None)


def variation_hebdomadaire(perf, index: Dict[tuple, object]) -> Optional[float]:
    """Variation d'une performance hebdomadaire vs la semaine précédente (calculée)."""
    if perf is None:
        return None
    precedente = semaine_precedente(perf.annee, perf.semaine)
    if precedente is None:
        return None
    prev_annee, prev_semaine = precedente
    precedent = index.get((getattr(perf, 'indicateur', None), prev_annee, prev_semaine))
    return taux_variation(perf_ca(perf), perf_ca(precedent) if precedent is not None else None)


def variation_perf_mensuelle(perf, index: Dict[tuple, object]) -> Optional[float]:
    """Variation mensuelle calculée, avec repli sur la colonne stockée."""
    return avec_fallback(variation_mensuelle(perf, index), perf)


def variation_perf_hebdomadaire(perf, index: Dict[tuple, object]) -> Optional[float]:
    """Variation hebdomadaire calculée, avec repli sur la colonne stockée."""
    return avec_fallback(variation_hebdomadaire(perf, index), perf)
