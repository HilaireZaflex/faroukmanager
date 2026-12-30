from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import os
import asyncio
import time
from datetime import datetime, timedelta

# Cache global en mémoire (survit aux requêtes, pas aux redémarrages)
_APP_CACHE = {}
_APP_CACHE_TIME = {}
CACHE_TTL = 600  # 10 minutes

def get_cache(key):
    if key in _APP_CACHE and (time.time() - _APP_CACHE_TIME.get(key, 0)) < CACHE_TTL:
        return _APP_CACHE[key]
    return None

def set_cache(key, value):
    _APP_CACHE[key] = value
    _APP_CACHE_TIME[key] = time.time()
from app.core.config import settings
from app.core.database import engine, Base
from app.api.routes import auth, pdv, dashboard, alerts, analytics, reports, performance, superviseurs, gestionnaires, potentialites, grades, envois, prospects, prospect_extras, indicators, commissions, evaluations, developpeurs, role_permissions, notifications, localites, analyse_perf, formations, activations, push, pdv_visites
import app.models  # noqa - ensures all models are registered

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Système de gestion intelligente du réseau PDV - Orange Mali"
)

# Servir les fichiers uploadés comme fichiers statiques.
# Le dossier `reclamations/` est VOLONTAIREMENT EXCLU : ses pièces jointes ne sont
# accessibles que via l'endpoint authentifié
# /api/reclamations/{id}/pieces-jointes/{piece_id}/fichier
class _UploadsStaticFiles(StaticFiles):
    _DOSSIERS_PRIVES = ("reclamations",)

    async def get_response(self, path, scope):
        if path.startswith(self._DOSSIERS_PRIVES):
            return Response(status_code=404)
        return await super().get_response(path, scope)


os.makedirs("uploads/energia", exist_ok=True)
os.makedirs("uploads/prospects", exist_ok=True)
os.makedirs("uploads/reclamations", exist_ok=True)
app.mount("/uploads", _UploadsStaticFiles(directory="uploads"), name="uploads")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://faroukdistribution.com",
        "https://www.faroukdistribution.com",
        "https://faroukmanager.onrender.com",
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:3002",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
        "https://faroukmanager-frontend-production-70a6.up.railway.app",
        "https://faroukmanager-frontend-production.up.railway.app",
        "https://faroukmanager-frontend.up.railway.app",
        "https://faroukmanager.up.railway.app",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)

from app.api.routes.challenge import router as challenge_router
from app.api.routes.nafama import router as nafama_router
from app.api.routes.energia import router as energia_router
from app.api.routes.indicateurs_award import router as award_router
from app.api.routes.appels_tc import router as appels_tc_router
from app.api.routes.missions_appels import router as missions_appels_router
from app.api.routes.appels_migration import router as appels_migration_router
from app.api.routes.reclamations import router as reclamations_router
from app.api.routes.eval_superviseurs import router as eval_sup_router
from app.api.routes.kaabu import router as kaabu_router
from app.api.routes.pdv_visites import router as pdv_visites_router
from app.api.routes.comptabilite import router as comptabilite_router
app.include_router(challenge_router, prefix="/api", tags=["Challenge Orange Awards"])
app.include_router(nafama_router, prefix="/api", tags=["NAFAMA"])
app.include_router(energia_router, prefix="/api", tags=["Vente Energia"])
app.include_router(award_router, prefix="/api", tags=["Indicateurs Award"])
app.include_router(appels_tc_router, prefix="/api", tags=["Appels TC"])
app.include_router(missions_appels_router, prefix="/api", tags=["Missions d'appels"])
app.include_router(appels_migration_router, prefix="/api", tags=["Appels Migration"])
app.include_router(reclamations_router, prefix="/api", tags=["Reclamations"])
app.include_router(eval_sup_router, prefix="/api", tags=["Evaluation Superviseurs"])
app.include_router(kaabu_router, prefix="/api", tags=["KAABU Mobile"])
app.include_router(auth.router, prefix="/api", tags=["Authentification"])
app.include_router(pdv.router, prefix="/api", tags=["PDV"])
app.include_router(localites.router, prefix="/api", tags=["Référentiel géographique"])
app.include_router(analyse_perf.router, prefix="/api", tags=["Analyse Performance"])
app.include_router(dashboard.router, prefix="/api", tags=["Dashboard"])
app.include_router(alerts.router, prefix="/api", tags=["Alertes"])
app.include_router(notifications.router, prefix="/api", tags=["Notifications"])
app.include_router(analytics.router, prefix="/api", tags=["Analytics IA"])
app.include_router(reports.router, prefix="/api", tags=["Rapports"])
app.include_router(performance.router, prefix="/api", tags=["Performances"])
app.include_router(superviseurs.router, prefix="/api", tags=["Superviseurs"])
app.include_router(gestionnaires.router, prefix="/api", tags=["Gestionnaires"])
app.include_router(potentialites.router, prefix="/api", tags=["Potentialites"])
app.include_router(grades.router, prefix="/api", tags=["Grades"])
app.include_router(envois.router, prefix="/api", tags=["Envois"])
app.include_router(prospects.router, prefix="/api", tags=["Prospection"])
app.include_router(prospect_extras.router, prefix="/api", tags=["Prospection - Extras"])
app.include_router(indicators.router, prefix="/api", tags=["Indicateurs"])
app.include_router(commissions.router, prefix="/api", tags=["Commissions"])
app.include_router(evaluations.router, prefix="/api", tags=["Évaluations"])
app.include_router(developpeurs.router, prefix="/api", tags=["Développeurs"])
app.include_router(role_permissions.router, prefix="/api", tags=["Permissions"])
app.include_router(formations.router, prefix="/api", tags=["Suivi Formation"])
app.include_router(activations.router, prefix="/api", tags=["Suivi des activations"])
app.include_router(push.router, prefix="/api", tags=["Notifications push"])
app.include_router(pdv_visites_router, prefix="/api", tags=["Rapports de visite PDV"])
app.include_router(comptabilite_router, prefix="/api", tags=["Comptabilité"])

@app.post("/api/rapports/generer-superviseur")
async def generer_rapport_superviseur(request: Request):
    """Génère un rapport HTML pour un superviseur et retourne un lien partageable."""
    import os, uuid, time
    from pathlib import Path
    from datetime import datetime, timedelta

    body = await request.json()
    html_content = body.get("html", "")
    superviseur = body.get("superviseur", "superviseur")
    mois = body.get("mois", "")
    annee = body.get("annee", "")

    if not html_content:
        return {"error": "HTML manquant"}

    # Dossier rapports
    rapports_dir = Path("/app/uploads/rapports")
    rapports_dir.mkdir(parents=True, exist_ok=True)

    # Nettoyer les anciens rapports (>24h)
    now = time.time()
    for f in rapports_dir.glob("*.html"):
        if now - f.stat().st_mtime > 86400:
            f.unlink(missing_ok=True)

    # Nom de fichier unique
    nom_safe = superviseur.replace(" ", "_").upper()[:30]
    filename = f"rapport_{nom_safe}_{mois}_{annee}_{uuid.uuid4().hex[:8]}.html"
    filepath = rapports_dir / filename

    # Écrire le HTML
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(html_content)

    # URL de téléchargement
    base_url = str(request.base_url).rstrip("/")
    url = f"{base_url}/uploads/rapports/{filename}"
    expire = (datetime.now() + timedelta(hours=24)).strftime("%d/%m/%Y à %H:%M")

    return {
        "success": True,
        "url": url,
        "filename": filename,
        "expire": expire,
        "superviseur": superviseur,
    }


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/version")
def version():
    """Version réellement déployée (utilisée pour vérifier un déploiement)."""
    return {
        "version": settings.APP_VERSION,
        "commit": (os.getenv("RAILWAY_GIT_COMMIT_SHA") or "")[:7],
        "branch": os.getenv("RAILWAY_GIT_BRANCH") or "",
    }

@app.get("/")
def root():
    return {"message": "FaroukManager API", "version": settings.APP_VERSION, "status": "running"}

@app.get("/reset-admin")
async def reset_admin():
    """Route temporaire pour réinitialiser le mot de passe admin"""
    from app.core.database import SessionLocal
    from app.core.security import get_password_hash
    from app.models.user import User, UserRole
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.email == settings.ADMIN_EMAIL).first()
        if admin:
            admin.hashed_password = get_password_hash(settings.ADMIN_PASSWORD)
            db.commit()
            return {"message": f"✅ Mot de passe admin réinitialisé pour {settings.ADMIN_EMAIL}"}
        else:
            admin = User(
                email=settings.ADMIN_EMAIL,
                nom="Administrateur",
                prenom="",
                hashed_password=get_password_hash(settings.ADMIN_PASSWORD),
                role=UserRole.ADMIN,
                is_active=True,
            )
            db.add(admin)
            db.commit()
            return {"message": f"✅ Admin créé: {settings.ADMIN_EMAIL}"}
    finally:
        db.close()

@app.on_event("startup")
async def auto_migrate():
    """Auto-migration: ajoute les colonnes/types manquants au démarrage."""
    from app.core.database import engine
    from sqlalchemy import text
    migrate_sqls = [
        # Colonnes activation équipe
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_superviseur VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_gestionnaire VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_teleconseillere VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_developpeur VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_type_pdv VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_data JSONB",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS conformity_review JSONB",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS conformity_corrections JSONB",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS conformity_submitted_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS conformity_reviewed_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS conformity_reviewed_by_id INTEGER REFERENCES users(id)",
        # Colonnes PDVs manquantes
        "ALTER TABLE pdvs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE pdvs ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE pdvs ADD COLUMN IF NOT EXISTS adresse VARCHAR(300)",
        "UPDATE prospects SET status = 'EN_ATTENTE_RC' WHERE status = 'VALIDEE_DEV'",
        # ── Prospection ENERGIA : installation et suivi par le prospecteur ──
        "ALTER TABLE prospects_energia ADD COLUMN IF NOT EXISTS statut VARCHAR(30) DEFAULT 'PROSPECT'",
        "ALTER TABLE prospects_energia ADD COLUMN IF NOT EXISTS date_installation DATE",
        "ALTER TABLE prospects_energia ADD COLUMN IF NOT EXISTS numero_batterie VARCHAR(100)",
        "ALTER TABLE prospects_energia ADD COLUMN IF NOT EXISTS date_activation DATE",
        "ALTER TABLE prospects_energia ADD COLUMN IF NOT EXISTS date_relance DATE",
        "ALTER TABLE pdvs ADD COLUMN IF NOT EXISTS developpeur VARCHAR(200)",
        "ALTER TABLE pdvs ADD COLUMN IF NOT EXISTS gestionnaire VARCHAR(200)",
        # Tables réclamations (sans FK pour éviter les erreurs de migration)
        "CREATE TABLE IF NOT EXISTS reclamations (id SERIAL PRIMARY KEY, titre VARCHAR(200), description TEXT, categorie VARCHAR(50) DEFAULT 'AUTRE', priorite VARCHAR(20) DEFAULT 'NORMAL', statut VARCHAR(30) DEFAULT 'OUVERTE', soumetteur_id INTEGER, soumetteur_nom VARCHAR(200), responsable_id INTEGER, responsable_nom VARCHAR(200), numero_pdv VARCHAR(20), nom_pdv VARCHAR(200), reponse TEXT, date_limite TIMESTAMP, date_prise_en_charge TIMESTAMP, date_resolution TIMESTAMP, note_satisfaction INTEGER, escaladee BOOLEAN DEFAULT FALSE, escalade_raison TEXT, nb_relances INTEGER DEFAULT 0, created_at TIMESTAMP DEFAULT NOW(), updated_at TIMESTAMP DEFAULT NOW())",
        "CREATE TABLE IF NOT EXISTS reclamation_commentaires (id SERIAL PRIMARY KEY, reclamation_id INTEGER, auteur_id INTEGER, auteur_nom VARCHAR(200), auteur_role VARCHAR(50), contenu TEXT, est_interne BOOLEAN DEFAULT FALSE, created_at TIMESTAMP DEFAULT NOW())",
        "CREATE TABLE IF NOT EXISTS reclamation_notifications (id SERIAL PRIMARY KEY, reclamation_id INTEGER, destinataire_id INTEGER, message TEXT, type_notif VARCHAR(50), lue BOOLEAN DEFAULT FALSE, created_at TIMESTAMP DEFAULT NOW())",
        # S'assurer que status est VARCHAR (supporte EN_ATTENTE_CONFORMITE)
        "ALTER TABLE prospects ALTER COLUMN status TYPE VARCHAR(50)",
        # Colonne role utilisateur en VARCHAR (supporte rôles personnalisés)
        "ALTER TABLE users ALTER COLUMN role TYPE VARCHAR(100)",
        # Colonne status prospect en VARCHAR (supporte EN_ATTENTE_CONFORMITE)
        "ALTER TABLE prospects ALTER COLUMN status TYPE VARCHAR(50)",
        "ALTER TABLE prospect_history ALTER COLUMN from_status TYPE VARCHAR(50)",
        "ALTER TABLE prospect_history ALTER COLUMN to_status TYPE VARCHAR(50)",
        # ── Suivi TC : lien des appels et des affectations vers les COMPTES utilisateurs ──
        "ALTER TABLE appels_tc ADD COLUMN IF NOT EXISTS indicateurs JSONB",
        "CREATE INDEX IF NOT EXISTS ix_appels_tc_tc_user_created ON appels_tc (tc_user_id, created_at)",
        "ALTER TABLE pdvs ADD COLUMN IF NOT EXISTS teleconseillere_user_id INTEGER",
        "CREATE INDEX IF NOT EXISTS ix_pdvs_teleconseillere_user_id ON pdvs (teleconseillere_user_id)",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_appels_tc_user') THEN ALTER TABLE appels_tc ADD CONSTRAINT fk_appels_tc_user FOREIGN KEY (tc_user_id) REFERENCES users(id); END IF; END $$",
        # Remplissage du lien PDV -> compte TC par correspondance de nom (idempotent : ne remplit que les NULL)
        "UPDATE pdvs SET teleconseillere_user_id = (SELECT u.id FROM users u WHERE UPPER(TRIM(COALESCE(u.prenom,'') || ' ' || COALESCE(u.nom,''))) = UPPER(TRIM(pdvs.teleconseillere)) AND POSITION('teleconseill' IN LOWER(COALESCE(u.role,''))) > 0 LIMIT 1) WHERE teleconseillere_user_id IS NULL AND teleconseillere IS NOT NULL AND TRIM(teleconseillere) <> ''",
        # ── Suivi TC : objectifs des téléconseillères (filet de sécurité, create_all fait déjà le travail) ──
        "CREATE TABLE IF NOT EXISTS tc_objectifs (id SERIAL PRIMARY KEY, tc_user_id INTEGER NOT NULL, annee INTEGER NOT NULL, mois INTEGER NOT NULL, objectif_appels INTEGER DEFAULT 0 NOT NULL, objectif_promesses INTEGER DEFAULT 0 NOT NULL, objectif_appels_jour INTEGER DEFAULT 0 NOT NULL, created_at TIMESTAMP DEFAULT NOW() NOT NULL, updated_at TIMESTAMP DEFAULT NOW() NOT NULL, CONSTRAINT uq_tc_objectif_periode UNIQUE (tc_user_id, annee, mois))",
        "CREATE INDEX IF NOT EXISTS ix_tc_objectifs_tc_user_id ON tc_objectifs (tc_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_tc_objectifs_periode ON tc_objectifs (annee, mois)",
        # ── Prospection : qualité du prospect renseignée par le développeur après visite ──
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS qualification VARCHAR(20)",
        "CREATE INDEX IF NOT EXISTS ix_prospects_qualification ON prospects (qualification)",
        "ALTER TABLE prospect_history ADD COLUMN IF NOT EXISTS qualification VARCHAR(20)",
        # ── Appels migration : dépôt des pièces au bureau (coché par la TC) ──
        "ALTER TABLE appels_migration ADD COLUMN IF NOT EXISTS pieces_au_bureau BOOLEAN DEFAULT FALSE NOT NULL",
        "ALTER TABLE appels_migration ADD COLUMN IF NOT EXISTS date_depot_bureau TIMESTAMP",
        "ALTER TABLE appels_migration ADD COLUMN IF NOT EXISTS depot_par_id INTEGER",
        "ALTER TABLE appels_migration ADD COLUMN IF NOT EXISTS depot_par_nom VARCHAR(200)",
        "CREATE INDEX IF NOT EXISTS ix_appels_migration_pieces_bureau ON appels_migration (pieces_au_bureau)",
        # ── KAABU : colonnes déclarées dans le modèle mais absentes des tables anciennes ──
        # Sans elles, les requêtes chargeant l'entité complète (db.query(KaabuTransaction))
        # échouent en PostgreSQL : colonne inexistante → 500 sur les dashboards hebdo + mensuel.
        "ALTER TABLE kaabu_transactions ADD COLUMN IF NOT EXISTS gestionnaire VARCHAR",
        "ALTER TABLE kaabu_transactions ADD COLUMN IF NOT EXISTS sous_zone VARCHAR",
        "CREATE INDEX IF NOT EXISTS ix_kaabu_transactions_gestionnaire ON kaabu_transactions (gestionnaire)",
        "CREATE INDEX IF NOT EXISTS ix_kaabu_transactions_sous_zone ON kaabu_transactions (sous_zone)",
        # ── Missions d'appels TC (créées par l'encadrement, exécutées par les TC) ──
        # Téléphone sur la fiche utilisateur : indispensable pour cibler une PERSONNE
        # (les PDV ont déjà leur propre téléphone).
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS telephone VARCHAR(50)",
        # ── Activité réelle : dernière requête authentifiée (JWT valide) ──
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen TIMESTAMP",
        # Tables de la fonctionnalité (filet de sécurité : create_all fait déjà le travail)
        """CREATE TABLE IF NOT EXISTS missions_appels (
            id SERIAL PRIMARY KEY,
            titre VARCHAR(250) NOT NULL,
            type_mission VARCHAR(40) DEFAULT 'AUTRE',
            consigne TEXT,
            objectif_texte TEXT,
            objectif_nb_appels INTEGER,
            objectif_nb_promesses INTEGER,
            objectif_taux_joignabilite DOUBLE PRECISION,
            commentaire_obligatoire BOOLEAN DEFAULT FALSE NOT NULL,
            statuts_autorises JSONB,
            date_debut DATE,
            echeance DATE,
            priorite VARCHAR(20) DEFAULT 'NORMALE',
            statut VARCHAR(20) DEFAULT 'ACTIVE',
            filtres JSONB,
            created_by_id INTEGER REFERENCES users(id),
            created_by_nom VARCHAR(200),
            created_at TIMESTAMP DEFAULT NOW() NOT NULL,
            updated_at TIMESTAMP DEFAULT NOW(),
            closed_at TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS mission_cibles (
            id SERIAL PRIMARY KEY,
            mission_id INTEGER NOT NULL REFERENCES missions_appels(id) ON DELETE CASCADE,
            type_cible VARCHAR(20) DEFAULT 'PDV' NOT NULL,
            pdv_id INTEGER REFERENCES pdvs(id),
            pdv_numero VARCHAR(50),
            target_user_id INTEGER REFERENCES users(id),
            motif TEXT,
            situation VARCHAR(200),
            assigned_to_id INTEGER REFERENCES users(id),
            assigned_to_nom VARCHAR(200),
            assigned_at TIMESTAMP,
            statut VARCHAR(20) DEFAULT 'A_APPELER' NOT NULL,
            nb_appels INTEGER DEFAULT 0 NOT NULL,
            dernier_appel_at TIMESTAMP,
            dernier_statut VARCHAR(60),
            abandon_motif TEXT,
            ordre INTEGER DEFAULT 0 NOT NULL,
            created_at TIMESTAMP DEFAULT NOW() NOT NULL,
            updated_at TIMESTAMP DEFAULT NOW()
        )""",
        "CREATE INDEX IF NOT EXISTS ix_missions_appels_statut_echeance ON missions_appels (statut, echeance)",
        "CREATE INDEX IF NOT EXISTS ix_missions_appels_createur ON missions_appels (created_by_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_mission_cibles_mission_statut ON mission_cibles (mission_id, statut)",
        "CREATE INDEX IF NOT EXISTS ix_mission_cibles_assigned ON mission_cibles (assigned_to_id, statut)",
        "CREATE INDEX IF NOT EXISTS ix_mission_cibles_pdv_numero ON mission_cibles (pdv_numero)",
        # Journal des appels : rattachement optionnel à une cible de mission
        "ALTER TABLE appels_tc ADD COLUMN IF NOT EXISTS mission_cible_id INTEGER REFERENCES mission_cibles(id)",
        "CREATE INDEX IF NOT EXISTS ix_appels_tc_mission_cible ON appels_tc (mission_cible_id)",
        # ── Référentiel géographique (Zones / Sous-zones / Quartiers) ──
        "CREATE TABLE IF NOT EXISTS localites (id SERIAL PRIMARY KEY, type VARCHAR(20) NOT NULL, nom VARCHAR(200) NOT NULL, created_at TIMESTAMP DEFAULT NOW())",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_localite_type_nom ON localites (type, nom)",
        "INSERT INTO localites (type, nom) SELECT DISTINCT 'ZONE', zone FROM pdvs WHERE zone IS NOT NULL AND TRIM(zone) <> '' ON CONFLICT (type, nom) DO NOTHING",
        "INSERT INTO localites (type, nom) SELECT DISTINCT 'SOUS_ZONE', sous_zone FROM pdvs WHERE sous_zone IS NOT NULL AND TRIM(sous_zone) <> '' ON CONFLICT (type, nom) DO NOTHING",
        "INSERT INTO localites (type, nom) SELECT DISTINCT 'QUARTIER', quartier FROM pdvs WHERE quartier IS NOT NULL AND TRIM(quartier) <> '' ON CONFLICT (type, nom) DO NOTHING",
        # ── Rapports de visite des PDV (écrans mobiles Urgence / Alertes) ──
        "CREATE TABLE IF NOT EXISTS pdv_visites (id SERIAL PRIMARY KEY, pdv_id INTEGER NOT NULL REFERENCES pdvs(id), user_id INTEGER NOT NULL REFERENCES users(id), type VARCHAR(20), commentaire TEXT, latitude DOUBLE PRECISION, longitude DOUBLE PRECISION, created_at TIMESTAMP DEFAULT NOW())",
        "CREATE INDEX IF NOT EXISTS ix_pdv_visites_pdv ON pdv_visites (pdv_id)",
        "CREATE INDEX IF NOT EXISTS ix_pdv_visites_user ON pdv_visites (user_id)",
        # ── Comptabilité : imports de relevés UV, lignes UV et quarantaine ──
        """CREATE TABLE IF NOT EXISTS comptabilite_imports (
            id SERIAL PRIMARY KEY,
            gestionnaire_id INTEGER REFERENCES users(id),
            fichier_nom VARCHAR(255),
            hash VARCHAR(64),
            date_import TIMESTAMP DEFAULT NOW() NOT NULL,
            periode_debut TIMESTAMP,
            periode_fin TIMESTAMP,
            nb_lignes INTEGER DEFAULT 0,
            nb_doublons INTEGER DEFAULT 0,
            nb_inconnus INTEGER DEFAULT 0,
            nb_remplacees INTEGER DEFAULT 0,
            statut VARCHAR(20) DEFAULT 'OK',
            created_by INTEGER REFERENCES users(id)
        )""",
        "CREATE INDEX IF NOT EXISTS ix_comptabilite_imports_hash ON comptabilite_imports (hash)",
        "CREATE INDEX IF NOT EXISTS ix_comptabilite_imports_gestionnaire ON comptabilite_imports (gestionnaire_id)",
        "CREATE INDEX IF NOT EXISTS ix_comptabilite_imports_date ON comptabilite_imports (date_import)",
        """CREATE TABLE IF NOT EXISTS comptabilite_lignes_uv (
            id SERIAL PRIMARY KEY,
            import_id INTEGER NOT NULL REFERENCES comptabilite_imports(id) ON DELETE CASCADE,
            pdv_id INTEGER NOT NULL REFERENCES pdvs(id),
            numero_pdv VARCHAR(100),
            date_heure TIMESTAMP NOT NULL,
            envoie BIGINT DEFAULT 0,
            retour BIGINT DEFAULT 0,
            solde_uv BIGINT DEFAULT 0
        )""",
        "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_import ON comptabilite_lignes_uv (import_id)",
        "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_pdv ON comptabilite_lignes_uv (pdv_id)",
        "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_date ON comptabilite_lignes_uv (date_heure)",
        "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_numero ON comptabilite_lignes_uv (numero_pdv)",
        """CREATE TABLE IF NOT EXISTS compta_numeros_inconnus (
            id SERIAL PRIMARY KEY,
            import_id INTEGER NOT NULL REFERENCES comptabilite_imports(id) ON DELETE CASCADE,
            numero VARCHAR(100),
            date_heure TIMESTAMP,
            envoie BIGINT DEFAULT 0,
            retour BIGINT DEFAULT 0,
            statut VARCHAR(20) DEFAULT 'A_RATTACHER',
            pdv_rattache_id INTEGER REFERENCES pdvs(id),
            created_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_import ON compta_numeros_inconnus (import_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_numero ON compta_numeros_inconnus (numero)",
        "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_statut ON compta_numeros_inconnus (statut)",
        "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_pdv ON compta_numeros_inconnus (pdv_rattache_id)",
        # ── Comptabilité Lot 2 : opérations en espèces + audit ──
        """CREATE TABLE IF NOT EXISTS compta_especes (
            id SERIAL PRIMARY KEY,
            pdv_id INTEGER NOT NULL REFERENCES pdvs(id),
            date DATE NOT NULL,
            type VARCHAR(10) NOT NULL,
            montant BIGINT NOT NULL,
            mode VARCHAR(10) NOT NULL,
            nom_banque VARCHAR(120),
            num_cheque VARCHAR(60),
            num_recu VARCHAR(60),
            auteur_id INTEGER NOT NULL REFERENCES users(id),
            statut VARCHAR(20) DEFAULT 'BROUILLON' NOT NULL,
            motif TEXT,
            modifiable_jusqu_a TIMESTAMP NOT NULL,
            created_at TIMESTAMP DEFAULT NOW() NOT NULL,
            updated_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_compta_especes_pdv ON compta_especes (pdv_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_especes_date ON compta_especes (date)",
        "CREATE INDEX IF NOT EXISTS ix_compta_especes_pdv_date ON compta_especes (pdv_id, date)",
        "CREATE INDEX IF NOT EXISTS ix_compta_especes_auteur ON compta_especes (auteur_id)",
        """CREATE TABLE IF NOT EXISTS compta_audit (
            id SERIAL PRIMARY KEY,
            table_nom VARCHAR(40) NOT NULL,
            enregistrement_id INTEGER NOT NULL,
            action VARCHAR(20) NOT NULL,
            ancienne_valeur JSON,
            nouvelle_valeur JSON,
            auteur_id INTEGER REFERENCES users(id),
            created_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_compta_audit_table ON compta_audit (table_nom)",
        "CREATE INDEX IF NOT EXISTS ix_compta_audit_enregistrement ON compta_audit (enregistrement_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_audit_table_enregistrement ON compta_audit (table_nom, enregistrement_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_audit_auteur ON compta_audit (auteur_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_audit_created ON compta_audit (created_at)",
        # ── Comptabilité Lot 3 : journées superviseur + validation gestionnaire ──
        """CREATE TABLE IF NOT EXISTS compta_journees (
            id SERIAL PRIMARY KEY,
            superviseur_id INTEGER NOT NULL REFERENCES users(id),
            superviseur_nom VARCHAR(200) NOT NULL,
            date DATE NOT NULL,
            solde_declare BIGINT,
            total_rentrees BIGINT DEFAULT 0,
            total_sorties BIGINT DEFAULT 0,
            solde_especes BIGINT DEFAULT 0,
            nb_operations INTEGER DEFAULT 0,
            ecart BIGINT,
            statut VARCHAR(20) DEFAULT 'EN_ATTENTE' NOT NULL,
            motif TEXT,
            gestionnaire_id INTEGER REFERENCES users(id),
            valide_par_id INTEGER REFERENCES users(id),
            date_validation TIMESTAMP,
            created_at TIMESTAMP DEFAULT NOW() NOT NULL,
            updated_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_compta_journees_superviseur ON compta_journees (superviseur_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_journees_date ON compta_journees (date)",
        "CREATE INDEX IF NOT EXISTS ix_compta_journees_statut ON compta_journees (statut)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_compta_journees_sup_date ON compta_journees (superviseur_id, date)",
        # ── Comptabilité Lot 5 : trésorerie / caisse des gestionnaires ──
        """CREATE TABLE IF NOT EXISTS compta_caisse_soldes_initiaux (
            id SERIAL PRIMARY KEY,
            gestionnaire_id INTEGER REFERENCES users(id),
            gestionnaire_nom VARCHAR(200) NOT NULL,
            date_reference DATE NOT NULL,
            montant BIGINT NOT NULL DEFAULT 0,
            created_by INTEGER REFERENCES users(id),
            created_at TIMESTAMP DEFAULT NOW() NOT NULL,
            updated_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_solde_init_gestionnaire_id ON compta_caisse_soldes_initiaux (gestionnaire_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_solde_init_gestionnaire_nom ON compta_caisse_soldes_initiaux (gestionnaire_nom)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_compta_caisse_solde_init_nom_date ON compta_caisse_soldes_initiaux (gestionnaire_nom, date_reference)",
        """CREATE TABLE IF NOT EXISTS compta_caisse_mouvements (
            id SERIAL PRIMARY KEY,
            type VARCHAR(30) NOT NULL,
            emetteur_id INTEGER REFERENCES users(id),
            emetteur_nom VARCHAR(200),
            emetteur_role VARCHAR(30),
            destinataire_id INTEGER REFERENCES users(id),
            destinataire_nom VARCHAR(200),
            date DATE NOT NULL,
            montant BIGINT NOT NULL,
            num_recu VARCHAR(60),
            motif TEXT,
            statut VARCHAR(20) DEFAULT 'BROUILLON' NOT NULL,
            modifiable_jusqu_a TIMESTAMP NOT NULL,
            auteur_id INTEGER REFERENCES users(id),
            created_at TIMESTAMP DEFAULT NOW() NOT NULL,
            updated_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_type ON compta_caisse_mouvements (type)",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_emetteur ON compta_caisse_mouvements (emetteur_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_destinataire ON compta_caisse_mouvements (destinataire_id)",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_date ON compta_caisse_mouvements (date)",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_statut ON compta_caisse_mouvements (statut)",
        "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_auteur ON compta_caisse_mouvements (auteur_id)",
    ]
    try:
        with engine.connect() as conn:
            for sql in migrate_sqls:
                try:
                    conn.execute(text(sql))
                    conn.commit()
                except Exception:
                    pass  # colonne existe déjà ou type déjà VARCHAR
            if engine.dialect.name == "sqlite":
                sqlite_conformity_columns = [
                    "ALTER TABLE prospects ADD COLUMN activation_data JSON",
                    "ALTER TABLE prospects ADD COLUMN conformity_review JSON",
                    "ALTER TABLE prospects ADD COLUMN conformity_corrections JSON",
                    "ALTER TABLE prospects ADD COLUMN conformity_submitted_at TIMESTAMP",
                    "ALTER TABLE prospects ADD COLUMN conformity_reviewed_at TIMESTAMP",
                    "ALTER TABLE prospects ADD COLUMN conformity_reviewed_by_id INTEGER REFERENCES users(id)",
                ]
                for sql in sqlite_conformity_columns:
                    try:
                        conn.execute(text(sql))
                        conn.commit()
                    except Exception:
                        pass  # colonne déjà présente
                # ── Suivi TC (SQLite : JSON au lieu de JSONB) ──
                for sql in [
                    "ALTER TABLE appels_tc ADD COLUMN indicateurs JSON",
                    "ALTER TABLE pdvs ADD COLUMN teleconseillere_user_id INTEGER",
                    "ALTER TABLE prospects ADD COLUMN qualification VARCHAR(20)",
                    "ALTER TABLE prospect_history ADD COLUMN qualification VARCHAR(20)",
                    # Colonnes d'activation équipe (parité avec PostgreSQL)
                    "ALTER TABLE prospects ADD COLUMN activation_superviseur VARCHAR(200)",
                    "ALTER TABLE prospects ADD COLUMN activation_gestionnaire VARCHAR(200)",
                    "ALTER TABLE prospects ADD COLUMN activation_teleconseillere VARCHAR(200)",
                    "ALTER TABLE prospects ADD COLUMN activation_developpeur VARCHAR(200)",
                    "ALTER TABLE prospects ADD COLUMN activation_type_pdv VARCHAR(200)",
                    # KAABU : parité avec PostgreSQL (SQLite ne supporte pas IF NOT EXISTS)
                    "ALTER TABLE kaabu_transactions ADD COLUMN gestionnaire VARCHAR",
                    # Appels migration : parité SQLite
                    "ALTER TABLE appels_migration ADD COLUMN pieces_au_bureau BOOLEAN DEFAULT 0",
                    "ALTER TABLE appels_migration ADD COLUMN date_depot_bureau TIMESTAMP",
                    "ALTER TABLE appels_migration ADD COLUMN depot_par_id INTEGER",
                    "ALTER TABLE appels_migration ADD COLUMN depot_par_nom VARCHAR(200)",
                    "ALTER TABLE kaabu_transactions ADD COLUMN sous_zone VARCHAR",
                    "CREATE INDEX IF NOT EXISTS ix_kaabu_transactions_gestionnaire ON kaabu_transactions (gestionnaire)",
                    "CREATE INDEX IF NOT EXISTS ix_kaabu_transactions_sous_zone ON kaabu_transactions (sous_zone)",
                    # ── Missions d'appels (parité SQLite : JSON au lieu de JSONB) ──
                    "ALTER TABLE users ADD COLUMN telephone VARCHAR(50)",
                    "ALTER TABLE users ADD COLUMN last_seen TIMESTAMP",
                    """CREATE TABLE IF NOT EXISTS missions_appels (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        titre VARCHAR(250) NOT NULL,
                        type_mission VARCHAR(40) DEFAULT 'AUTRE',
                        consigne TEXT,
                        objectif_texte TEXT,
                        objectif_nb_appels INTEGER,
                        objectif_nb_promesses INTEGER,
                        objectif_taux_joignabilite FLOAT,
                        commentaire_obligatoire BOOLEAN DEFAULT 0 NOT NULL,
                        statuts_autorises JSON,
                        date_debut DATE,
                        echeance DATE,
                        priorite VARCHAR(20) DEFAULT 'NORMALE',
                        statut VARCHAR(20) DEFAULT 'ACTIVE',
                        filtres JSON,
                        created_by_id INTEGER REFERENCES users(id),
                        created_by_nom VARCHAR(200),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL,
                        updated_at TIMESTAMP,
                        closed_at TIMESTAMP
                    )""",
                    """CREATE TABLE IF NOT EXISTS mission_cibles (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        mission_id INTEGER NOT NULL REFERENCES missions_appels(id) ON DELETE CASCADE,
                        type_cible VARCHAR(20) DEFAULT 'PDV' NOT NULL,
                        pdv_id INTEGER REFERENCES pdvs(id),
                        pdv_numero VARCHAR(50),
                        target_user_id INTEGER REFERENCES users(id),
                        motif TEXT,
                        situation VARCHAR(200),
                        assigned_to_id INTEGER REFERENCES users(id),
                        assigned_to_nom VARCHAR(200),
                        assigned_at TIMESTAMP,
                        statut VARCHAR(20) DEFAULT 'A_APPELER' NOT NULL,
                        nb_appels INTEGER DEFAULT 0 NOT NULL,
                        dernier_appel_at TIMESTAMP,
                        dernier_statut VARCHAR(60),
                        abandon_motif TEXT,
                        ordre INTEGER DEFAULT 0 NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL,
                        updated_at TIMESTAMP
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_missions_appels_statut_echeance ON missions_appels (statut, echeance)",
                    "CREATE INDEX IF NOT EXISTS ix_missions_appels_createur ON missions_appels (created_by_id, created_at)",
                    "CREATE INDEX IF NOT EXISTS ix_mission_cibles_mission_statut ON mission_cibles (mission_id, statut)",
                    "CREATE INDEX IF NOT EXISTS ix_mission_cibles_assigned ON mission_cibles (assigned_to_id, statut)",
                    "CREATE INDEX IF NOT EXISTS ix_mission_cibles_pdv_numero ON mission_cibles (pdv_numero)",
                    "ALTER TABLE appels_tc ADD COLUMN mission_cible_id INTEGER REFERENCES mission_cibles(id)",
                    "CREATE INDEX IF NOT EXISTS ix_appels_tc_mission_cible ON appels_tc (mission_cible_id)",
                    # Référentiel géographique (parité SQLite)
                    "CREATE TABLE IF NOT EXISTS localites (id INTEGER PRIMARY KEY AUTOINCREMENT, type VARCHAR(20) NOT NULL, nom VARCHAR(200) NOT NULL, created_at TIMESTAMP)",
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_localite_type_nom ON localites (type, nom)",
                    "INSERT OR IGNORE INTO localites (type, nom) SELECT DISTINCT 'ZONE', zone FROM pdvs WHERE zone IS NOT NULL AND TRIM(zone) <> ''",
                    "INSERT OR IGNORE INTO localites (type, nom) SELECT DISTINCT 'SOUS_ZONE', sous_zone FROM pdvs WHERE sous_zone IS NOT NULL AND TRIM(sous_zone) <> ''",
                    "INSERT OR IGNORE INTO localites (type, nom) SELECT DISTINCT 'QUARTIER', quartier FROM pdvs WHERE quartier IS NOT NULL AND TRIM(quartier) <> ''",
                    # Rapports de visite des PDV (parité SQLite)
                    "CREATE TABLE IF NOT EXISTS pdv_visites (id INTEGER PRIMARY KEY AUTOINCREMENT, pdv_id INTEGER NOT NULL REFERENCES pdvs(id), user_id INTEGER NOT NULL REFERENCES users(id), type VARCHAR(20), commentaire TEXT, latitude FLOAT, longitude FLOAT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
                    "CREATE INDEX IF NOT EXISTS ix_pdv_visites_pdv ON pdv_visites (pdv_id)",
                    "CREATE INDEX IF NOT EXISTS ix_pdv_visites_user ON pdv_visites (user_id)",
                    # ── Comptabilité (parité SQLite) ──
                    """CREATE TABLE IF NOT EXISTS comptabilite_imports (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        gestionnaire_id INTEGER REFERENCES users(id),
                        fichier_nom VARCHAR(255),
                        hash VARCHAR(64),
                        date_import TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL,
                        periode_debut TIMESTAMP,
                        periode_fin TIMESTAMP,
                        nb_lignes INTEGER DEFAULT 0,
                        nb_doublons INTEGER DEFAULT 0,
                        nb_inconnus INTEGER DEFAULT 0,
                        nb_remplacees INTEGER DEFAULT 0,
                        statut VARCHAR(20) DEFAULT 'OK',
                        created_by INTEGER REFERENCES users(id)
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_comptabilite_imports_hash ON comptabilite_imports (hash)",
                    "CREATE INDEX IF NOT EXISTS ix_comptabilite_imports_gestionnaire ON comptabilite_imports (gestionnaire_id)",
                    "CREATE INDEX IF NOT EXISTS ix_comptabilite_imports_date ON comptabilite_imports (date_import)",
                    """CREATE TABLE IF NOT EXISTS comptabilite_lignes_uv (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        import_id INTEGER NOT NULL REFERENCES comptabilite_imports(id) ON DELETE CASCADE,
                        pdv_id INTEGER NOT NULL REFERENCES pdvs(id),
                        numero_pdv VARCHAR(100),
                        date_heure TIMESTAMP NOT NULL,
                        envoie BIGINT DEFAULT 0,
                        retour BIGINT DEFAULT 0,
                        solde_uv BIGINT DEFAULT 0
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_import ON comptabilite_lignes_uv (import_id)",
                    "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_pdv ON comptabilite_lignes_uv (pdv_id)",
                    "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_date ON comptabilite_lignes_uv (date_heure)",
                    "CREATE INDEX IF NOT EXISTS ix_comptabilite_lignes_uv_numero ON comptabilite_lignes_uv (numero_pdv)",
                    """CREATE TABLE IF NOT EXISTS compta_numeros_inconnus (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        import_id INTEGER NOT NULL REFERENCES comptabilite_imports(id) ON DELETE CASCADE,
                        numero VARCHAR(100),
                        date_heure TIMESTAMP,
                        envoie BIGINT DEFAULT 0,
                        retour BIGINT DEFAULT 0,
                        statut VARCHAR(20) DEFAULT 'A_RATTACHER',
                        pdv_rattache_id INTEGER REFERENCES pdvs(id),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_import ON compta_numeros_inconnus (import_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_numero ON compta_numeros_inconnus (numero)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_statut ON compta_numeros_inconnus (statut)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_numeros_inconnus_pdv ON compta_numeros_inconnus (pdv_rattache_id)",
                    # ── Comptabilité Lot 2 : opérations en espèces + audit (parité SQLite) ──
                    """CREATE TABLE IF NOT EXISTS compta_especes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        pdv_id INTEGER NOT NULL REFERENCES pdvs(id),
                        date DATE NOT NULL,
                        type VARCHAR(10) NOT NULL,
                        montant BIGINT NOT NULL,
                        mode VARCHAR(10) NOT NULL,
                        nom_banque VARCHAR(120),
                        num_cheque VARCHAR(60),
                        num_recu VARCHAR(60),
                        auteur_id INTEGER NOT NULL REFERENCES users(id),
                        statut VARCHAR(20) DEFAULT 'BROUILLON' NOT NULL,
                        motif TEXT,
                        modifiable_jusqu_a TIMESTAMP NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_compta_especes_pdv ON compta_especes (pdv_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_especes_date ON compta_especes (date)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_especes_pdv_date ON compta_especes (pdv_id, date)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_especes_auteur ON compta_especes (auteur_id)",
                    """CREATE TABLE IF NOT EXISTS compta_audit (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        table_nom VARCHAR(40) NOT NULL,
                        enregistrement_id INTEGER NOT NULL,
                        action VARCHAR(20) NOT NULL,
                        ancienne_valeur JSON,
                        nouvelle_valeur JSON,
                        auteur_id INTEGER REFERENCES users(id),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_compta_audit_table ON compta_audit (table_nom)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_audit_enregistrement ON compta_audit (enregistrement_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_audit_table_enregistrement ON compta_audit (table_nom, enregistrement_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_audit_auteur ON compta_audit (auteur_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_audit_created ON compta_audit (created_at)",
                    # ── Comptabilité Lot 3 : journées superviseur + validation gestionnaire (parité SQLite) ──
                    """CREATE TABLE IF NOT EXISTS compta_journees (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        superviseur_id INTEGER NOT NULL REFERENCES users(id),
                        superviseur_nom VARCHAR(200) NOT NULL,
                        date DATE NOT NULL,
                        solde_declare BIGINT,
                        total_rentrees BIGINT DEFAULT 0,
                        total_sorties BIGINT DEFAULT 0,
                        solde_especes BIGINT DEFAULT 0,
                        nb_operations INTEGER DEFAULT 0,
                        ecart BIGINT,
                        statut VARCHAR(20) DEFAULT 'EN_ATTENTE' NOT NULL,
                        motif TEXT,
                        gestionnaire_id INTEGER REFERENCES users(id),
                        valide_par_id INTEGER REFERENCES users(id),
                        date_validation TIMESTAMP,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_compta_journees_superviseur ON compta_journees (superviseur_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_journees_date ON compta_journees (date)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_journees_statut ON compta_journees (statut)",
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_compta_journees_sup_date ON compta_journees (superviseur_id, date)",
                    # ── Comptabilité Lot 5 : trésorerie / caisse des gestionnaires (parité SQLite) ──
                    """CREATE TABLE IF NOT EXISTS compta_caisse_soldes_initiaux (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        gestionnaire_id INTEGER REFERENCES users(id),
                        gestionnaire_nom VARCHAR(200) NOT NULL,
                        date_reference DATE NOT NULL,
                        montant BIGINT NOT NULL DEFAULT 0,
                        created_by INTEGER REFERENCES users(id),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_solde_init_gestionnaire_id ON compta_caisse_soldes_initiaux (gestionnaire_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_solde_init_gestionnaire_nom ON compta_caisse_soldes_initiaux (gestionnaire_nom)",
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_compta_caisse_solde_init_nom_date ON compta_caisse_soldes_initiaux (gestionnaire_nom, date_reference)",
                    """CREATE TABLE IF NOT EXISTS compta_caisse_mouvements (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        type VARCHAR(30) NOT NULL,
                        emetteur_id INTEGER REFERENCES users(id),
                        emetteur_nom VARCHAR(200),
                        emetteur_role VARCHAR(30),
                        destinataire_id INTEGER REFERENCES users(id),
                        destinataire_nom VARCHAR(200),
                        date DATE NOT NULL,
                        montant BIGINT NOT NULL,
                        num_recu VARCHAR(60),
                        motif TEXT,
                        statut VARCHAR(20) DEFAULT 'BROUILLON' NOT NULL,
                        modifiable_jusqu_a TIMESTAMP NOT NULL,
                        auteur_id INTEGER REFERENCES users(id),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
                    )""",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_type ON compta_caisse_mouvements (type)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_emetteur ON compta_caisse_mouvements (emetteur_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_destinataire ON compta_caisse_mouvements (destinataire_id)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_date ON compta_caisse_mouvements (date)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_statut ON compta_caisse_mouvements (statut)",
                    "CREATE INDEX IF NOT EXISTS ix_compta_caisse_mvt_auteur ON compta_caisse_mouvements (auteur_id)",
                ]:
                    try:
                        conn.execute(text(sql))
                        conn.commit()
                    except Exception:
                        pass  # colonne déjà présente
                try:
                    conn.execute(text("UPDATE pdvs SET teleconseillere_user_id = (SELECT u.id FROM users u WHERE UPPER(TRIM(COALESCE(u.prenom,'') || ' ' || COALESCE(u.nom,''))) = UPPER(TRIM(pdvs.teleconseillere)) LIMIT 1) WHERE teleconseillere_user_id IS NULL AND teleconseillere IS NOT NULL AND TRIM(teleconseillere) <> ''"))
                    conn.commit()
                except Exception:
                    pass  # remplissage non bloquant
        # ── Accès « Missions d'appels » pour l'encadrement (+ accès Conformité) ──
        try:
            from app.api.routes.role_permissions import ensure_missions_menu
            ensure_missions_menu()
        except Exception as e:
            print(f"⚠️ ensure_missions_menu : {e}")
        # ── Accès « Analyse Performance » pour l'encadrement ──
        try:
            from app.api.routes.role_permissions import ensure_analyse_perf_menu
            ensure_analyse_perf_menu()
        except Exception as e:
            print(f"⚠️ ensure_analyse_perf_menu : {e}")
        # ── Accès « Paramètres » + « Suivi TC » au Responsable Produit & Qualité ──
        try:
            from app.api.routes.role_permissions import ensure_rpqo_menus
            ensure_rpqo_menus()
        except Exception as e:
            print(f"⚠️ ensure_rpqo_menus : {e}")
        # ── Suivi Formation : accès encadrement + catalogue par défaut ──
        try:
            from app.api.routes.role_permissions import ensure_formations_menu
            ensure_formations_menu()
        except Exception as e:
            print(f"⚠️ ensure_formations_menu : {e}")
        try:
            from app.api.routes.role_permissions import ensure_activations_menu
            ensure_activations_menu()
        except Exception as e:
            print(f"⚠️ ensure_activations_menu : {e}")
        try:
            from app.api.routes.role_permissions import ensure_comptabilite_menu
            ensure_comptabilite_menu()
        except Exception as e:
            print(f"⚠️ ensure_comptabilite_menu : {e}")
        try:
            from app.core.database import SessionLocal
            from app.services.formation_import import assurer_modules_defaut
            _db_formations = SessionLocal()
            try:
                _crees = assurer_modules_defaut(_db_formations)
                if _crees:
                    print(f"✅ Suivi Formation : {_crees} module(s) créé(s)")
            finally:
                _db_formations.close()
        except Exception as e:
            print(f"⚠️ modules Suivi Formation : {e}")
        print("✅ Auto-migration prospects OK")
    except Exception as e:
        print(f"⚠️ Auto-migration prospects: {e}")

    # ── Suivi TC : conserver l'accès des rôles qui l'avaient EN DUR (manager, rc) ──
    # Opération additive et unique (marquée par un drapeau) : aucune permission n'est retirée.
    try:
        from app.core.database import SessionLocal
        from app.api.routes.role_permissions import RolePermission
        from sqlalchemy.orm.attributes import flag_modified
        db2 = SessionLocal()
        try:
            for role_id in ("manager", "rc"):
                row = db2.query(RolePermission).filter(RolePermission.role_id == role_id).first()
                if not row:
                    continue
                cfg = dict(row.sidebar_config or {})
                if cfg.get("_suivi_tc_added"):
                    continue
                menus = list(cfg.get("menus") or [])
                if "suivi_tc" not in menus:
                    menus.append("suivi_tc")
                cfg["menus"] = menus
                cfg["_suivi_tc_added"] = True
                row.sidebar_config = cfg
                flag_modified(row, "sidebar_config")
            db2.commit()
        finally:
            db2.close()
    except Exception as e:
        print(f"⚠️ Migration permissions Suivi TC: {e}")

    # ── Réclamations : règles de routage par défaut (idempotent) ──
    try:
        from app.core.database import SessionLocal
        from app.models.reclamation import ReclamationRoutage
        from app.api.routes.reclamations import ROUTAGE_DEFAUT
        db3 = SessionLocal()
        try:
            for cat, role in ROUTAGE_DEFAUT.items():
                existe = db3.query(ReclamationRoutage).filter(ReclamationRoutage.categorie == cat).first()
                if not existe:
                    db3.add(ReclamationRoutage(categorie=cat, role_cible=role, actif=True))
            db3.commit()
        finally:
            db3.close()
    except Exception as e:
        print(f"⚠️ Routage réclamations: {e}")

    # ── Réclamations : conserver l'accès de TOUS les rôles (menu historiquement visible partout) ──
    # Additif et unique (drapeau) : l'administrateur peut ensuite le retirer rôle par rôle.
    try:
        from app.core.database import SessionLocal
        from app.api.routes.role_permissions import RolePermission
        from sqlalchemy.orm.attributes import flag_modified
        db4 = SessionLocal()
        try:
            for row in db4.query(RolePermission).all():
                if str(row.role_id).startswith("user_"):
                    continue  # les extras individuels ne sont pas concernés
                cfg = dict(row.sidebar_config or {})
                if cfg.get("_reclamations_added"):
                    continue
                menus = list(cfg.get("menus") or [])
                if "reclamations" not in menus:
                    menus.append("reclamations")
                cfg["menus"] = menus
                cfg["_reclamations_added"] = True
                row.sidebar_config = cfg
                flag_modified(row, "sidebar_config")
            db4.commit()
        finally:
            db4.close()
    except Exception as e:
        print(f"⚠️ Migration permissions Réclamations: {e}")

    # ── Orange Awards : rendre le menu visible par les managers et le RC ──
    # Additif et unique (drapeau) : l'administrateur peut ensuite l'ajuster.
    try:
        from app.core.database import SessionLocal
        from app.api.routes.role_permissions import RolePermission
        from sqlalchemy.orm.attributes import flag_modified
        db5 = SessionLocal()
        try:
            for role_id in ("manager", "rc"):
                row = db5.query(RolePermission).filter(RolePermission.role_id == role_id).first()
                if not row:
                    continue
                cfg = dict(row.sidebar_config or {})
                if cfg.get("_challenge_added"):
                    continue
                menus = list(cfg.get("menus") or [])
                if "challenge" not in menus:
                    menus.append("challenge")
                cfg["menus"] = menus
                cfg["_challenge_added"] = True
                row.sidebar_config = cfg
                flag_modified(row, "sidebar_config")
            db5.commit()
        finally:
            db5.close()
    except Exception as e:
        print(f"⚠️ Migration permissions Orange Awards: {e}")

@app.on_event("startup")
async def startup_event():
    # Précalculer les données lentes en arrière-plan
    asyncio.create_task(warmup_cache())

async def warmup_cache():
    """Précalculer les données lentes au démarrage"""
    import asyncio
    await asyncio.sleep(5)  # Attendre que le serveur soit prêt
    try:
        from app.core.database import SessionLocal
        from app.ai.predictions import get_at_risk_pdvs, forecast_network_ca
        db = SessionLocal()
        print("🔥 Warmup cache: calcul des prédictions...")
        at_risk = get_at_risk_pdvs(db, threshold=0.3)
        forecast = forecast_network_ca(db, horizon_weeks=4)
        set_cache("predictions", {"at_risk": at_risk, "forecast": forecast})
        print(f"✅ Warmup terminé: {len(at_risk)} PDVs à risque calculés")
        db.close()
    except Exception as e:
        print(f"⚠️ Warmup échoué: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Lot 4 — Rappel comptable de 15 h (Mali = UTC+0)
#
# Une tâche de fond vérifie toutes les 5 minutes s'il est 15 h (UTC). Une seule
# fois par jour (date mémorisée en mémoire), elle notifie chaque gestionnaire
# actif qui n'a pas encore importé son relevé. L'idempotence est aussi assurée
# en base par le template 'compta_rappel_import' des notifications du jour.
# ─────────────────────────────────────────────────────────────────────────────

_COMPTA_RAPPEL_DERNIERE_DATE = None
_COMPTA_RAPPEL_TITRE = "⏰ Relevé comptable du jour non importé"
_COMPTA_RAPPEL_MESSAGE = (
    "Vous n'avez pas encore importé le relevé de vos PDV aujourd'hui. "
    "Merci de le faire avant la fin de journée."
)
_COMPTA_RAPPEL_TEMPLATE = "compta_rappel_import"


def _compta_rappel_gestionnaires_actifs(db):
    from app.models.user import User

    users = db.query(User).filter(User.is_active.is_(True)).all()
    return [
        u for u in users
        if str(u.role or "").lower().replace("userrole.", "") == "gestionnaire"
    ]


def _compta_rappel_imports_du_jour(db, start, end) -> set:
    from sqlalchemy import func, or_

    from app.models.comptabilite import ComptaImport

    gid = func.coalesce(ComptaImport.gestionnaire_id, ComptaImport.created_by)
    rows = (
        db.query(gid)
        .filter(
            ComptaImport.date_import >= start,
            ComptaImport.date_import < end,
            or_(
                ComptaImport.statut.is_(None),
                ComptaImport.statut != "ERREUR",
            ),
        )
        .distinct()
        .all()
    )
    return {int(r[0]) for r in rows if r[0] is not None}


def _compta_rappel_deja_envoye(db, user_id: int, start, end) -> bool:
    from app.models.prospect_extras import Notification

    return db.query(Notification.id).filter(
        Notification.recipient_user_id == user_id,
        Notification.template == _COMPTA_RAPPEL_TEMPLATE,
        Notification.created_at >= start,
        Notification.created_at < end,
    ).first() is not None


def _envoyer_rappels_compta() -> None:
    """Crée les notifications in-app + push pour les imports manquants du jour."""
    from app.core.database import SessionLocal
    from app.services.notification_service import create_notif
    from app.services.push_service import envoyer_push

    now = datetime.utcnow()
    start = datetime(now.year, now.month, now.day)
    end = start + timedelta(days=1)

    db = SessionLocal()
    try:
        gestionnaires = _compta_rappel_gestionnaires_actifs(db)
        imported = _compta_rappel_imports_du_jour(db, start, end)
        for u in gestionnaires:
            if u.id in imported:
                continue
            if _compta_rappel_deja_envoye(db, u.id, start, end):
                continue
            try:
                create_notif(
                    db,
                    user_id=u.id,
                    title=_COMPTA_RAPPEL_TITRE,
                    message=_COMPTA_RAPPEL_MESSAGE,
                    payload={"type": "COMPTA_RAPPEL", "url": "/comptabilite"},
                    template=_COMPTA_RAPPEL_TEMPLATE,
                    envoyer_push_notif=False,
                )
                envoyer_push(
                    u.id,
                    titre=_COMPTA_RAPPEL_TITRE,
                    message=_COMPTA_RAPPEL_MESSAGE,
                    url="/comptabilite",
                )
            except Exception as e:
                db.rollback()
                print(f"⚠️ Rappel compta {u.id}: {e}")
    finally:
        db.close()


async def boucle_rappel_compta():
    """Boucle de fond : vérifie toutes les 5 minutes s'il est 15 h UTC."""
    global _COMPTA_RAPPEL_DERNIERE_DATE
    while True:
        try:
            now = datetime.utcnow()
            today = now.date()
            if now.hour == 15 and _COMPTA_RAPPEL_DERNIERE_DATE != today:
                try:
                    await asyncio.to_thread(_envoyer_rappels_compta)
                    _COMPTA_RAPPEL_DERNIERE_DATE = today
                except Exception as e:
                    print(f"⚠️ Rappel comptable 15 h échoué: {e}")
        except Exception as e:
            print(f"⚠️ Boucle rappel comptable : {e}")
        await asyncio.sleep(300)


@app.on_event("startup")
async def startup_rappel_compta():
    """Démarre le rappel de 15 h sans jamais faire planter le startup."""
    try:
        asyncio.create_task(boucle_rappel_compta())
    except Exception as e:
        print(f"⚠️ Impossible de démarrer le rappel comptable: {e}")


@app.on_event("startup")
async def startup_event_original():
    from app.core.security import get_password_hash
    from app.core.database import SessionLocal
    from app.models.user import User, UserRole
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.email == settings.ADMIN_EMAIL).first()
        if admin:
            # Toujours mettre à jour le mot de passe avec celui des variables d'env
            admin.hashed_password = get_password_hash(settings.ADMIN_PASSWORD)
            db.commit()
            print(f"✅ Mot de passe admin mis à jour: {settings.ADMIN_EMAIL}")
        if not admin:
            admin_user = User(
                email=settings.ADMIN_EMAIL,
                nom=settings.ADMIN_NAME,
                hashed_password=get_password_hash(settings.ADMIN_PASSWORD),
                role=UserRole.ADMIN,
                is_active=True
            )
            db.add(admin_user)
            db.commit()
            print(f"✅ Admin créé: {settings.ADMIN_EMAIL}")
    finally:
        db.close()




@app.get("/clean-orphan-performances")
async def clean_orphan_performances():
    """Supprime les performances (mensuelle/hebdo) liées à des PDVs DESACTIVES ou inexistants"""
    from app.core.database import SessionLocal
    from sqlalchemy import text

    db = SessionLocal()
    try:
        # Récupérer uniquement les IDs de PDVs ACTIFS (non désactivés)
        valid_ids = {row[0] for row in db.execute(
            text("SELECT id FROM pdvs WHERE statut != 'DESACTIVE'")
        ).fetchall()}

        total_pdvs = db.execute(text("SELECT COUNT(*) FROM pdvs")).scalar()
        
        if not valid_ids:
            return {"message": "Aucun PDV valide trouvé", "pdvs_valides": 0}

        ids_str = ','.join(str(i) for i in valid_ids)

        # Supprimer performances mensuelles orphelines
        result_monthly = db.execute(text(
            f"DELETE FROM monthly_performances WHERE pdv_id NOT IN ({ids_str})"
        ))
        deleted_monthly = result_monthly.rowcount

        # Supprimer performances hebdomadaires orphelines
        result_weekly = db.execute(text(
            f"DELETE FROM weekly_performances WHERE pdv_id NOT IN ({ids_str})"
        ))
        deleted_weekly = result_weekly.rowcount

        db.commit()
        return {
            "message": "✅ Nettoyage terminé",
            "performances_mensuelles_supprimees": deleted_monthly,
            "performances_hebdomadaires_supprimees": deleted_weekly,
            "pdvs_valides": len(valid_ids),
            "pdvs_total_en_base": total_pdvs,
            "pdvs_desactives": total_pdvs - len(valid_ids)
        }
    finally:
        db.close()

@app.get("/update-taux-variation")
async def update_taux_variation():
    """Recalcule le taux_variation (semaine N vs N-1) pour toutes les performances hebdo"""
    from app.core.database import SessionLocal
    from app.models.performance import WeeklyPerformance
    from sqlalchemy import text
    db = SessionLocal()
    try:
        # Récupérer toutes les semaines distinctes
        semaines = db.execute(text(
            "SELECT DISTINCT annee, semaine FROM weekly_performances ORDER BY annee, semaine"
        )).fetchall()
        
        updated = 0
        for annee, semaine in semaines:
            sem_prec = semaine - 1 if semaine > 1 else 52
            annee_prec = annee if semaine > 1 else annee - 1
            
            # Mettre à jour taux_variation pour chaque PDV
            db.execute(text(f"""
                UPDATE weekly_performances w
                SET taux_variation = CASE 
                    WHEN prev.ca > 0 THEN ROUND(((w.ca - prev.ca) / prev.ca * 100)::numeric, 2)
                    WHEN w.ca > 0 THEN 100.0
                    ELSE 0.0
                END
                FROM (
                    SELECT pdv_id, ca FROM weekly_performances
                    WHERE annee = {annee_prec} AND semaine = {sem_prec}
                ) prev
                WHERE w.pdv_id = prev.pdv_id
                AND w.annee = {annee} AND w.semaine = {semaine}
            """))
            updated += db.execute(text(
                f"SELECT COUNT(*) FROM weekly_performances WHERE annee={annee} AND semaine={semaine}"
            )).scalar()
        
        db.commit()
        return {"message": f"✅ taux_variation recalculé", "semaines_traitees": len(semaines), "lignes_total": updated}
    finally:
        db.close()

@app.get("/purge-desactives")
async def purge_desactives():
    """Supprime définitivement les PDVs DESACTIVES et toutes leurs données liées"""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        # Récupérer les IDs des PDVs DESACTIVES
        desactives = db.execute(text("SELECT id, numero_pdv FROM pdvs WHERE statut = 'DESACTIVE'")).fetchall()
        if not desactives:
            return {"message": "✅ Aucun PDV DESACTIVE trouvé", "supprimés": 0}
        
        ids = [str(row[0]) for row in desactives]
        numeros = [row[1] for row in desactives]
        ids_str = ','.join(ids)
        
        # Trouver toutes les tables qui ont une FK vers pdvs via information_schema
        fk_tables = db.execute(text("""
            SELECT tc.table_name, kcu.column_name
            FROM information_schema.table_constraints AS tc
            JOIN information_schema.key_column_usage AS kcu
                ON tc.constraint_name = kcu.constraint_name
            JOIN information_schema.referential_constraints AS rc
                ON tc.constraint_name = rc.constraint_name
            JOIN information_schema.table_constraints AS ccu
                ON ccu.constraint_name = rc.unique_constraint_name
            WHERE tc.constraint_type = 'FOREIGN KEY'
            AND ccu.table_name = 'pdvs'
        """)).fetchall()
        
        stats = {}
        for table_name, col_name in fk_tables:
            try:
                n = db.execute(text(f'DELETE FROM "{table_name}" WHERE "{col_name}" IN ({ids_str})')).rowcount
                if n > 0:
                    stats[table_name] = n
            except Exception as e:
                stats[f"{table_name}_erreur"] = str(e)[:50]
        
        # Supprimer les PDVs eux-mêmes
        del_pdvs = db.execute(text("DELETE FROM pdvs WHERE statut = 'DESACTIVE'")).rowcount
        
        db.commit()
        return {
            "message": f"✅ Purge complète terminée",
            "pdvs_supprimes": del_pdvs,
            "donnees_liees_supprimees": stats,
            "numeros_supprimes": numeros[:10]
        }
    except Exception as e:
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/api/reseau/equipe")
async def get_equipe_reseau():
    """Retourne la liste de toute l'équipe réseau avec leurs numéros de téléphone"""
    from app.core.database import SessionLocal
    from app.models.pdv import PDV
    from sqlalchemy import text

    db = SessionLocal()
    try:
        # Créer la table si elle n'existe pas
        try:
            db.execute(text("""
                CREATE TABLE IF NOT EXISTS equipe_reseau (
                    id SERIAL PRIMARY KEY,
                    nom VARCHAR(200) NOT NULL,
                    role VARCHAR(50) NOT NULL,
                    telephone VARCHAR(50),
                    email VARCHAR(100),
                    zone VARCHAR(100),
                    UNIQUE(nom, role)
                )
            """))
            db.commit()
        except Exception as e:
            db.rollback()

        # Charger les numéros sauvegardés
        try:
            phones_rows = db.execute(text("SELECT nom, role, telephone, zone FROM equipe_reseau")).fetchall()
            phones = {(r[0], r[1]): {"telephone": r[2], "zone": r[3]} for r in phones_rows}
        except:
            phones = {}

        pdvs = db.query(PDV).filter(PDV.statut != 'DESACTIVE').all()

        superviseurs    = {}
        gestionnaires   = {}
        developpeurs    = {}
        teleconseilleres = {}
        rc              = {}
        conformite      = {}

        EXCLUS = {'AU BUREAU', 'NAN', 'NONE', '', '1172'}

        # 1. Extraire depuis les PDVs
        for p in pdvs:
            for attr, dct, role in [
                ('superviseur', superviseurs, 'superviseur'),
                ('gestionnaire', gestionnaires, 'gestionnaire'),
                ('developpeur', developpeurs, 'developpeur'),
                ('teleconseillere', teleconseilleres, 'teleconseillere'),
            ]:
                val = getattr(p, attr, None)
                if val and val.strip().upper() not in {e.upper() for e in EXCLUS}:
                    nom = val.strip()
                    if nom not in dct:
                        info = phones.get((nom, role), {})
                        dct[nom] = {
                            "telephone": info.get("telephone", "") if isinstance(info, dict) else "",
                            "zone": info.get("zone", "") if isinstance(info, dict) else "",
                        }

        # 2. Compléter avec la table equipe_reseau (membres manuels + ceux absents des PDVs)
        role_map = {
            'superviseur':    superviseurs,
            'gestionnaire':   gestionnaires,
            'developpeur':    developpeurs,
            'teleconseillere':teleconseilleres,
            'rc':             rc,
            'conformite':     conformite,
        }
        for nom_db, role_db in [(r[0], r[1]) for r in phones.keys()]:
            if role_db in role_map and nom_db not in role_map[role_db]:
                info = phones.get((nom_db, role_db), {})
                role_map[role_db][nom_db] = {
                    "telephone": info.get("telephone", "") if isinstance(info, dict) else "",
                    "zone": info.get("zone", "") if isinstance(info, dict) else "",
                }

        def to_list(dct):
            return [{"nom": k, "telephone": v.get("telephone",""), "zone": v.get("zone","")} for k, v in sorted(dct.items())]

        # 3. Ajouter les rôles custom (tous les rôles dans equipe_reseau non présents dans role_map)
        custom_roles = {}
        for (nom_db, role_db), info in phones.items():
            if role_db not in role_map:
                # Rôle custom — clé = role_db + 's' (ex: commercial → commercials)
                key = role_db + 's'
                if key not in custom_roles:
                    custom_roles[key] = {}
                custom_roles[key][nom_db] = {
                    "telephone": info.get("telephone", "") if isinstance(info, dict) else "",
                    "zone": info.get("zone", "") if isinstance(info, dict) else "",
                }

        result = {
            "superviseurs":    to_list(superviseurs),
            "gestionnaires":   to_list(gestionnaires),
            "developpeurs":    to_list(developpeurs),
            "teleconseilleres":to_list(teleconseilleres),
            "rc":              to_list(rc),
            "conformite":      to_list(conformite),
        }
        # Ajouter les rôles custom dans le résultat
        for key, dct in custom_roles.items():
            result[key] = to_list(dct)

        return result
    finally:
        db.close()

@app.post("/api/reseau/equipe/update")
async def update_equipe_reseau(data: dict):
    """Sauvegarde les numéros de téléphone de l'équipe réseau"""
    from app.core.database import SessionLocal
    from sqlalchemy import text

    db = SessionLocal()
    try:
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS equipe_reseau (
                id SERIAL PRIMARY KEY,
                nom VARCHAR(200) NOT NULL,
                role VARCHAR(50) NOT NULL,
                telephone VARCHAR(50),
                email VARCHAR(100),
                zone VARCHAR(100),
                UNIQUE(nom, role)
            )
        """))
        db.commit()

        membres = data.get('membres', [])
        updated = 0
        for m in membres:
            nom = m.get('nom', '').strip()
            role = m.get('role', '').strip()
            tel = m.get('telephone', '').strip()
            if nom and role:
                db.execute(text("""
                    INSERT INTO equipe_reseau (nom, role, telephone)
                    VALUES (:nom, :role, :tel)
                    ON CONFLICT (nom, role) DO UPDATE SET telephone = :tel
                """), {"nom": nom, "role": role, "tel": tel})
                updated += 1

        db.commit()
        return {"message": f"✅ {updated} numéros sauvegardés", "updated": updated}
    except Exception as e:
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


@app.post("/api/reseau/equipe/add")
async def add_membre_equipe(data: dict):
    """Ajoute un nouveau membre à l'équipe réseau"""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        nom   = data.get('nom', '').strip()
        role  = data.get('role', '').strip()
        tel   = data.get('telephone', '').strip()
        email = data.get('email', '').strip()
        zone  = data.get('zone', '').strip()
        if not nom or not role:
            return {"error": "Nom et rôle obligatoires"}
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS equipe_reseau (
                id SERIAL PRIMARY KEY,
                nom VARCHAR(200) NOT NULL,
                role VARCHAR(50) NOT NULL,
                telephone VARCHAR(50),
                email VARCHAR(100),
                zone VARCHAR(100),
                UNIQUE(nom, role)
            )
        """))
        db.execute(text("""
            INSERT INTO equipe_reseau (nom, role, telephone, email, zone)
            VALUES (:nom, :role, :tel, :email, :zone)
            ON CONFLICT (nom, role) DO UPDATE
            SET telephone=:tel, email=:email, zone=:zone
        """), {"nom": nom, "role": role, "tel": tel, "email": email, "zone": zone})
        db.commit()
        return {"success": True, "message": f"✅ {nom} ajouté(e) comme {role}"}
    except Exception as e:
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


@app.put("/api/reseau/equipe/{role}/{nom_encoded}")
async def update_membre_equipe(role: str, nom_encoded: str, data: dict):
    """Met à jour les infos d'un membre de l'équipe"""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    import urllib.parse
    db = SessionLocal()
    try:
        nom = urllib.parse.unquote(nom_encoded)
        tel   = data.get('telephone', '').strip()
        email = data.get('email', '').strip()
        zone  = data.get('zone', '').strip()
        new_nom = data.get('nom', nom).strip()
        db.execute(text("""
            UPDATE equipe_reseau SET nom=:new_nom, telephone=:tel, email=:email, zone=:zone
            WHERE nom=:nom AND role=:role
        """), {"nom": nom, "role": role, "new_nom": new_nom, "tel": tel, "email": email, "zone": zone})
        db.commit()
        return {"success": True, "message": f"✅ {new_nom} mis à jour"}
    except Exception as e:
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


@app.delete("/api/reseau/equipe/{role}/{nom_encoded}")
async def delete_membre_equipe(role: str, nom_encoded: str):
    """Supprime un membre de l'équipe réseau"""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    import urllib.parse
    db = SessionLocal()
    try:
        nom = urllib.parse.unquote(nom_encoded)
        db.execute(text("DELETE FROM equipe_reseau WHERE nom=:nom AND role=:role"), {"nom": nom, "role": role})
        db.commit()
        return {"success": True, "message": f"✅ {nom} supprimé(e)"}
    except Exception as e:
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/db-info")
async def db_info():
    """Diagnostic: affiche quelle base de données est utilisée"""
    from app.core.config import settings
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        url = settings.DATABASE_URL
        db_type = "postgresql" if "postgresql" in url or "postgres" in url else "sqlite"
        # Compter les tables
        if db_type == "postgresql":
            tables = db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).fetchall()
        else:
            tables = db.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
        
        pdv_count = db.execute(text("SELECT COUNT(*) FROM pdvs")).scalar()
        perf_monthly = db.execute(text("SELECT COUNT(*) FROM monthly_performances")).scalar()
        perf_weekly = db.execute(text("SELECT COUNT(*) FROM weekly_performances")).scalar()
        
        return {
            "db_type": db_type,
            "database_url_prefix": url[:30] + "...",
            "tables": [t[0] for t in tables],
            "pdvs": pdv_count,
            "monthly_performances": perf_monthly,
            "weekly_performances": perf_weekly
        }
    finally:
        db.close()

@app.get("/clean-nan-pdvs")
async def clean_nan_pdvs():
    """Nettoie tous les champs 'nan' (string) stockés en base dans la table pdvs"""
    from app.core.database import SessionLocal
    from app.models.pdv import PDV
    from sqlalchemy import text

    NAN_VALUES = ('nan', 'NaN', 'None', 'none', 'NAT', 'nat')
    STRING_FIELDS = [
        'nom', 'numero_personnel', 'zone', 'sous_zone', 'quartier',
        'commune', 'superviseur', 'gestionnaire', 'teleconseillere',
        'developpeur', 'adresse', 'telephone', 'email_contact',
        'nom_gerant', 'notes', 'segment', 'date_mise_a_jour'
    ]

    db = SessionLocal()
    try:
        pdvs = db.query(PDV).all()
        updated = 0
        for pdv in pdvs:
            changed = False
            for field in STRING_FIELDS:
                val = getattr(pdv, field, None)
                if isinstance(val, str) and val.strip() in NAN_VALUES:
                    setattr(pdv, field, None)
                    changed = True
            if changed:
                updated += 1
        db.commit()
        return {
            "message": f"✅ Nettoyage terminé : {updated} PDVs mis à jour sur {len(pdvs)} total",
            "pdvs_updated": updated,
            "pdvs_total": len(pdvs)
        }
    finally:
        db.close()

@app.post("/debug-create-prospect")
async def debug_create_prospect(request: Request):
    """Debug endpoint: simule exactement create_prospect et retourne l'erreur complète"""
    import traceback
    from app.core.database import SessionLocal
    from app.models.user import User
    from app.schemas.prospect import ProspectCreate
    from app.services.prospection_service import create_prospect
    db = SessionLocal()
    try:
        body = await request.json()
        admin = db.query(User).filter(User.email == "admin@faroukmanager.com").first()
        payload = ProspectCreate(**body)
        p = create_prospect(db, payload, admin)
        return {"success": True, "id": p.id, "reference": p.reference}
    except Exception as e:
        db.rollback()
        return {"error": str(e), "traceback": traceback.format_exc()[-2000:]}
    finally:
        db.close()

@app.get("/migrate-prospect-tables")
async def migrate_prospect_tables():
    """Migration: crée les tables prospect_history et prospect_attachments si manquantes"""
    from app.core.database import engine
    from sqlalchemy import text
    results = []
    sqls = [
        """CREATE TABLE IF NOT EXISTS prospect_history (
            id SERIAL PRIMARY KEY,
            prospect_id INTEGER REFERENCES prospects(id) ON DELETE CASCADE NOT NULL,
            user_id INTEGER REFERENCES users(id),
            decision_type VARCHAR(50) NOT NULL,
            from_status VARCHAR(50),
            to_status VARCHAR(50),
            comment TEXT,
            extra JSON,
            created_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS prospect_attachments (
            id SERIAL PRIMARY KEY,
            prospect_id INTEGER REFERENCES prospects(id) ON DELETE CASCADE NOT NULL,
            kind VARCHAR(50) DEFAULT 'AUTRE' NOT NULL,
            filename VARCHAR(500) NOT NULL,
            file_path VARCHAR(1000) NOT NULL,
            file_size INTEGER,
            mime_type VARCHAR(100),
            uploaded_by_id INTEGER REFERENCES users(id),
            uploaded_at TIMESTAMP DEFAULT NOW() NOT NULL
        )""",
    ]
    with engine.connect() as conn:
        for sql in sqls:
            try:
                conn.execute(text(sql))
                conn.commit()
                table = sql.split("IF NOT EXISTS ")[1].split(" ")[0]
                results.append({"table": table, "status": "OK"})
            except Exception as e:
                results.append({"sql": sql[:60], "status": str(e)[:100]})
    return {"results": results}

@app.get("/migrate-prospect-enums")
async def migrate_prospect_enums():
    """Migration: crée les types Enum PostgreSQL manquants pour la table prospects"""
    from app.core.database import engine
    from sqlalchemy import text
    enums = [
        ("idtype", ["CNI", "NINA", "PASSEPORT", "PERMIS", "AUTRE"]),
        ("localtype", ["BOUTIQUE_FIXE", "KIOSQUE", "TABLE", "MOBILE", "AUTRE"]),
        ("frequentationlevel", ["TRES_FREQUENTE", "MOYENNE", "FAIBLE"]),
        ("prospectstatus", ["NOUVELLE", "EN_VISITE", "VALIDEE_DEV", "REFUSEE_DEV", "EN_ATTENTE_RC", "APPROUVEE_RC", "REFUSEE_RC", "PUCE_ATTRIBUEE", "EN_ATTENTE_CONFORMITE", "PUCE_ACTIVEE", "ANNULEE"]),
        ("decisiontype", ["SUBMIT", "ASSIGN_VISIT", "DEV_APPROVE", "DEV_REJECT", "RC_APPROVE", "RC_REJECT", "ASSIGN_PUCE", "ACTIVATE", "CANCEL", "NOTE"]),
    ]
    results = []
    with engine.connect() as conn:
        for enum_name, values in enums:
            vals = ", ".join([f"'{v}'" for v in values])
            try:
                conn.execute(text(f"CREATE TYPE {enum_name} AS ENUM ({vals})"))
                conn.commit()
                results.append({"enum": enum_name, "status": "CREATED"})
            except Exception as e:
                err = str(e)
                if "already exists" in err:
                    results.append({"enum": enum_name, "status": "ALREADY_EXISTS"})
                else:
                    results.append({"enum": enum_name, "status": err[:80]})
        # Modifier les colonnes pour utiliser les bons types
        alter_sqls = [
            "ALTER TABLE prospects ALTER COLUMN type_local TYPE VARCHAR(50)",
            "ALTER TABLE prospects ALTER COLUMN frequentation TYPE VARCHAR(50)",
            "ALTER TABLE prospects ALTER COLUMN piece_identite_type TYPE VARCHAR(50)",
            "ALTER TABLE prospects ALTER COLUMN status TYPE VARCHAR(50)",
        ]
        for sql in alter_sqls:
            try:
                conn.execute(text(sql))
                conn.commit()
                results.append({"sql": sql[:60], "status": "OK"})
            except Exception as e:
                results.append({"sql": sql[:60], "status": str(e)[:80]})
    return {"results": results}

@app.get("/backfill-activation-team")
async def backfill_activation_team():
    """Backfill: copie superviseur/gestionnaire/TC/dev depuis le PDV lié vers le prospect (anciens activés)."""
    from app.core.database import engine
    from sqlalchemy import text
    try:
        with engine.connect() as conn:
            result = conn.execute(text("""
                UPDATE prospects p
                SET activation_superviseur   = COALESCE(p.activation_superviseur, pdv.superviseur),
                    activation_gestionnaire  = COALESCE(p.activation_gestionnaire, pdv.gestionnaire),
                    activation_teleconseillere = COALESCE(p.activation_teleconseillere, pdv.teleconseillere),
                    activation_developpeur   = COALESCE(p.activation_developpeur, pdv.developpeur),
                    activation_type_pdv      = COALESCE(p.activation_type_pdv, CAST(pdv.type_pdv AS VARCHAR))
                FROM pdvs pdv
                WHERE p.activated_pdv_id = pdv.id
                  AND p.status = 'PUCE_ACTIVEE'
                  AND (p.activation_superviseur IS NULL OR p.activation_superviseur = ''
                       OR p.activation_type_pdv IS NULL OR p.activation_type_pdv = '')
            """))
            conn.commit()
            return {"status": "OK", "updated": result.rowcount}
    except Exception as e:
        return {"status": "ERROR", "detail": str(e)[:200]}


@app.get("/migrate-activation-columns")
async def migrate_activation_columns():
    """Migration: ajoute les colonnes activation_superviseur/gestionnaire/teleconseillere/developpeur."""
    from app.core.database import engine
    from sqlalchemy import text
    cols = [
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_superviseur VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_gestionnaire VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_teleconseillere VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activation_developpeur VARCHAR(200)",
    ]
    results = []
    with engine.connect() as conn:
        for sql in cols:
            try:
                conn.execute(text(sql))
                conn.commit()
                results.append({"sql": sql.split("IF NOT EXISTS ")[1], "status": "OK"})
            except Exception as e:
                results.append({"sql": sql.split("IF NOT EXISTS ")[1], "status": str(e)[:100]})
    return {"results": results}


@app.get("/migrate-conformite-status")
async def migrate_conformite_status():
    """Migration: ajoute EN_ATTENTE_CONFORMITE à la colonne status (enum ou varchar)."""
    from app.core.database import engine
    from sqlalchemy import text
    results = []
    with engine.connect() as conn:
        # 1) Si c'est un Enum PostgreSQL, ajouter la valeur
        try:
            conn.execute(text("ALTER TYPE prospectstatus ADD VALUE IF NOT EXISTS 'EN_ATTENTE_CONFORMITE'"))
            conn.commit()
            results.append({"action": "ADD ENUM VALUE", "status": "OK"})
        except Exception as e:
            results.append({"action": "ADD ENUM VALUE", "status": str(e)[:120]})
        # 2) S'assurer que la colonne est VARCHAR (plus flexible)
        try:
            conn.execute(text("ALTER TABLE prospects ALTER COLUMN status TYPE VARCHAR(50)"))
            conn.commit()
            results.append({"action": "ALTER TO VARCHAR", "status": "OK"})
        except Exception as e:
            err = str(e)
            if "already" in err.lower():
                results.append({"action": "ALTER TO VARCHAR", "status": "ALREADY_VARCHAR"})
            else:
                results.append({"action": "ALTER TO VARCHAR", "status": err[:120]})
        # 3) Vérifier que le filtre marche
        try:
            row = conn.execute(text("SELECT COUNT(*) FROM prospects WHERE status = 'EN_ATTENTE_CONFORMITE'")).scalar()
            results.append({"action": "TEST FILTER", "count": row, "status": "OK"})
        except Exception as e:
            results.append({"action": "TEST FILTER", "status": str(e)[:120]})
    return {"results": results}


@app.get("/migrate-prospect-columns")
async def migrate_prospect_columns():
    """Migration: ajoute les colonnes manquantes à la table prospects"""
    from app.core.database import engine
    from sqlalchemy import text
    migrations = [
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS submitted_by_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS assigned_dev_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS assigned_dev_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS sla_visit_due_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS dev_decision VARCHAR(20)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS dev_notes TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS dev_decided_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS sla_rc_due_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS rc_decision VARCHAR(20)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS rc_notes TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS rc_decided_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS rc_decided_by_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS assigned_puce VARCHAR(100)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS puce_assigned_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS sla_activation_due_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activated_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activated_by_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS cancelled_reason TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS cancelled_by_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS ai_score FLOAT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS ai_recommendation TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS ai_go_nogo VARCHAR(10)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS ai_risk_factors TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS ai_analyzed_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS latitude FLOAT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS longitude FLOAT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS pdv_adresse VARCHAR(500)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS pdv_nom_lieu VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS concurrents JSON",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS notes TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS visit_assigned_to_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS visit_assigned_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS dev_decision_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS dev_decision_comment TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS visit_attempts INTEGER DEFAULT 0",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS rc_decision_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS rc_decision_by_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS rc_decision_comment TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS puce_assigned_to_id INTEGER REFERENCES users(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS puce_numero VARCHAR(100)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activated_pdv_id INTEGER REFERENCES pdvs(id)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS puce_assigned_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS type_local VARCHAR(50) DEFAULT 'BOUTIQUE_FIXE'",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS frequentation VARCHAR(50)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS piece_identite_type VARCHAR(50)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS telephone_secondaire VARCHAR(50)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS quartier VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS adresse VARCHAR(500)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS piece_identite_numero VARCHAR(100)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS fait_om BOOLEAN DEFAULT FALSE",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS om_commission_mensuelle FLOAT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS om_ca_mensuel FLOAT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS om_ancienne_puce VARCHAR(100)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS om_raison_changement TEXT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS capital_demarrage FLOAT",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS source_financement VARCHAR(200)",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS sla_visit_due_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS sla_rc_due_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS sla_activation_due_at TIMESTAMP",
        "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS activated_at TIMESTAMP",
    ]
    results = []
    with engine.connect() as conn:
        for sql in migrations:
            try:
                conn.execute(text(sql))
                conn.commit()
                results.append({"sql": sql[:60], "status": "OK"})
            except Exception as e:
                results.append({"sql": sql[:60], "status": str(e)[:80]})
    return {"migrations": results}

@app.get("/apply-fix-pdv-history/{hist_id}")
async def apply_fix_pdv_history(hist_id: int):
    """Injecter manuellement l'ancien gérant dans l'historique PDV."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        db.execute(text("""
            UPDATE pdv_history SET
                ancien_nom_gerant = 'OUMAR TANGARA',
                ancien_telephone = '71551558',
                ancien_superviseur = 'MAMADOU OUATTARA',
                ancien_gestionnaire = 'SEKOU DEMBELE',
                ancien_zone = 'GRAND MARCHE',
                ancien_sous_zone = 'GRAND MARCHE COMATEX',
                ancien_type_pdv = 'RS',
                ancien_statut = 'ACTIF',
                ancien_date_activation = '2026-06-30',
                event_type = 'ACTIVATION'
            WHERE id = :id
        """), {"id": hist_id})
        db.commit()
        return {"status": "ok", "message": f"Historique {hist_id} mis à jour avec l'ancien gérant OUMAR TANGARA"}
    except Exception as e:
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/fix-pdv-history/{numero_pdv}")
async def fix_pdv_history(numero_pdv: str):
    """Diagnostic historique PDV."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        # Chercher le PDV
        pdv_row = db.execute(text("SELECT id, numero_pdv, nom_gerant, telephone, gestionnaire, superviseur, zone, sous_zone, statut FROM pdvs WHERE numero_pdv = :n"), {"n": numero_pdv}).fetchone()
        if not pdv_row:
            return {"error": f"PDV {numero_pdv} introuvable"}

        pdv_dict = {
            "id": pdv_row[0], "numero_pdv": pdv_row[1], "nom_gerant": pdv_row[2],
            "telephone": pdv_row[3], "gestionnaire": pdv_row[4], "superviseur": pdv_row[5],
            "zone": pdv_row[6], "sous_zone": pdv_row[7], "statut": pdv_row[8],
        }

        # Chercher l'historique existant
        hist_row = db.execute(text(
            "SELECT id, event_type, ancien_nom_gerant, nouveau_nom_gerant, created_at FROM pdv_history WHERE numero_pdv = :n ORDER BY created_at DESC LIMIT 1"
        ), {"n": numero_pdv}).fetchone()

        hist_dict = None
        if hist_row:
            hist_dict = {
                "id": hist_row[0], "event_type": hist_row[1],
                "ancien_nom_gerant": hist_row[2], "nouveau_nom_gerant": hist_row[3],
                "created_at": str(hist_row[4]),
            }

        # Chercher dans monthly_performances
        try:
            perf_row = db.execute(text(
                "SELECT nom_gerant, gestionnaire, superviseur, zone FROM monthly_performances WHERE numero_pdv = :n AND nom_gerant IS NOT NULL ORDER BY mois DESC LIMIT 1"
            ), {"n": numero_pdv}).fetchone()
            perf_dict = {"nom_gerant": perf_row[0], "gestionnaire": perf_row[1], "superviseur": perf_row[2], "zone": perf_row[3]} if perf_row else None
        except Exception as e:
            perf_dict = {"error": str(e)}

        return {
            "pdv_actuel": pdv_dict,
            "historique": hist_dict,
            "donnees_depuis_performances": perf_dict,
        }
    except Exception as e:
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/api/custom-roles")
async def get_custom_roles():
    """Retourne les rôles custom depuis la base de données."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS custom_roles (
                id VARCHAR(100) PRIMARY KEY,
                label VARCHAR(200) NOT NULL,
                color VARCHAR(20) DEFAULT '#4a9eff',
                locked BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """))
        db.commit()
        rows = db.execute(text("SELECT id, label, color, locked FROM custom_roles ORDER BY label")).fetchall()
        return [{"id": r[0], "label": r[1], "color": r[2], "locked": r[3]} for r in rows]
    except Exception as e:
        return []
    finally:
        db.close()

@app.post("/api/custom-roles")
async def create_custom_role(data: dict):
    """Crée un rôle custom en base de données."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        role_id = data.get('id', '').strip()
        label = data.get('label', '').strip()
        color = data.get('color', '#4a9eff')
        if not role_id or not label:
            return {"error": "id et label obligatoires"}
        db.execute(text("""
            INSERT INTO custom_roles (id, label, color, locked)
            VALUES (:id, :label, :color, FALSE)
            ON CONFLICT (id) DO UPDATE SET label=:label, color=:color
        """), {"id": role_id, "label": label, "color": color})
        db.commit()
        return {"success": True, "id": role_id, "label": label}
    except Exception as e:
        return {"error": str(e)}
    finally:
        db.close()

@app.delete("/api/custom-roles/{role_id}")
async def delete_custom_role(role_id: str):
    """Supprime un rôle custom."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM custom_roles WHERE id=:id AND locked=FALSE"), {"id": role_id})
        db.commit()
        return {"success": True}
    except Exception as e:
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/check-users")
async def check_users():
    """Vérifie les utilisateurs en base."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        users = db.execute(text("SELECT id, email, nom, role, is_active FROM users ORDER BY id")).fetchall()
        return [{"id": r[0], "email": r[1], "nom": r[2], "role": r[3], "is_active": r[4]} for r in users]
    except Exception as e:
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/migrate-commercial-role")
async def migrate_commercial_role():
    """Ajoute le rôle commercial à l'enum PostgreSQL."""
    from app.core.database import engine
    from sqlalchemy import text
    with engine.connect() as conn:
        try:
            conn.execute(text("ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'COMMERCIAL'"))
            conn.commit()
            return {"status": "ok", "message": "Rôle commercial ajouté à l'enum PostgreSQL"}
        except Exception as e:
            return {"status": "info", "message": str(e)}

@app.get("/reset-commercial-permissions")
async def reset_commercial_permissions():
    """Réinitialise les permissions de tous les commerciaux — prospection uniquement."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        comms = db.execute(text("SELECT id, nom, prenom FROM users WHERE role = 'commercial'")).fetchall()
        updated = []
        for c in comms:
            user_key = f"user_{c[0]}"
            existing = db.execute(text("SELECT id FROM role_permissions WHERE role_id = :key"), {"key": user_key}).fetchone()
            if existing:
                db.execute(text("UPDATE role_permissions SET menus = '[\"prospection\"]', dashboards = '[]' WHERE role_id = :key"), {"key": user_key})
            else:
                db.execute(text("INSERT INTO role_permissions (role_id, menus, dashboards) VALUES (:key, '[\"prospection\"]', '[]')"), {"key": user_key})
            updated.append(f"{c[1]} {c[2]} (id:{c[0]})")
        db.commit()
        return {"status": "ok", "commerciaux_mis_a_jour": updated}
    except Exception as e:
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/reset-developer-permissions")
async def reset_developer_permissions():
    """Réinitialise les permissions de tous les développeurs — supprime les dashboards."""
    from app.core.database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        # Récupérer tous les users avec rôle développeur
        devs = db.execute(text("SELECT id, nom, prenom FROM users WHERE role = 'DEVELOPPEUR' OR role = 'developpeur'")).fetchall()
        updated = []
        for dev in devs:
            user_key = f"user_{dev[0]}"
            # Mettre à jour les permissions : aucun dashboard, seulement pdvs + prospection
            db.execute(text("""
                UPDATE role_permissions
                SET menus = '["pdvs", "prospection"]', dashboards = '[]'
                WHERE role_id = :key
            """), {"key": user_key})
            # Si pas encore de ligne, créer
            existing = db.execute(text("SELECT id FROM role_permissions WHERE role_id = :key"), {"key": user_key}).fetchone()
            if not existing:
                db.execute(text("""
                    INSERT INTO role_permissions (role_id, menus, dashboards)
                    VALUES (:key, '["pdvs", "prospection"]', '[]')
                """), {"key": user_key})
            updated.append(f"{dev[1]} {dev[2]} (id:{dev[0]})")
        db.commit()
        return {"status": "ok", "developpeurs_mis_a_jour": updated}
    except Exception as e:
        return {"error": str(e)}
    finally:
        db.close()

@app.get("/migrate-pdv-history")
async def migrate_pdv_history():
    """Migration: crée la table pdv_history si elle n'existe pas encore."""
    from app.core.database import engine
    from sqlalchemy import text, inspect
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    if 'pdv_history' in tables:
        return {"status": "ok", "message": "Table pdv_history existe déjà"}
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS pdv_history (
                id SERIAL PRIMARY KEY,
                pdv_id INTEGER REFERENCES pdvs(id) ON DELETE CASCADE,
                numero_pdv VARCHAR,
                event_type VARCHAR NOT NULL,
                created_at TIMESTAMP DEFAULT NOW(),
                created_by VARCHAR,
                prospect_reference VARCHAR,
                prospect_id INTEGER,
                ancien_nom_gerant VARCHAR, ancien_telephone VARCHAR,
                ancien_superviseur VARCHAR, ancien_gestionnaire VARCHAR,
                ancien_teleconseillere VARCHAR, ancien_developpeur VARCHAR,
                ancien_zone VARCHAR, ancien_sous_zone VARCHAR,
                ancien_quartier VARCHAR, ancien_adresse VARCHAR,
                ancien_statut VARCHAR, ancien_type_pdv VARCHAR,
                ancien_date_activation TIMESTAMP,
                nouveau_nom_gerant VARCHAR, nouveau_telephone VARCHAR,
                nouveau_superviseur VARCHAR, nouveau_gestionnaire VARCHAR,
                nouveau_teleconseillere VARCHAR, nouveau_developpeur VARCHAR,
                nouveau_zone VARCHAR, nouveau_sous_zone VARCHAR,
                nouveau_quartier VARCHAR, nouveau_adresse VARCHAR,
                nouveau_type_pdv VARCHAR,
                workflow_steps JSONB,
                comment TEXT,
                extra JSONB
            )
        """))
        conn.commit()
    return {"status": "ok", "message": "Table pdv_history créée avec succès"}

@app.get("/migrate-pdv-columns")
async def migrate_pdv_columns():
    """Migration temporaire: ajoute les colonnes manquantes à la table pdvs"""
    from app.core.database import engine
    from sqlalchemy import text
    results = []
    with engine.connect() as conn:
        for col, col_type in [("single_wallet", "VARCHAR"), ("date_mise_a_jour", "VARCHAR")]:
            try:
                conn.execute(text(f"ALTER TABLE pdvs ADD COLUMN {col} {col_type}"))
                conn.commit()
                results.append(f"✅ Colonne {col} ajoutée")
            except Exception as e:
                results.append(f"⚠️ {col}: déjà existante ou erreur: {str(e)}")
    return {"message": "Migration terminée", "results": results}
