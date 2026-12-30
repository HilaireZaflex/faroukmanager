import React, { useState, useEffect, useMemo } from 'react';
import { useQuery, useQueryClient } from 'react-query';
import * as XLSX from 'xlsx';
import api from '../services/api';
import useAuthStore from '../store/authStore';
import './ComptabilitePage.css';

// ─────────────────────────────────────────────────────────────────────────────
// Helpers d'affichage
// ─────────────────────────────────────────────────────────────────────────────

const fmtMontant = (value) => {
  const n = Number(value || 0);
  return new Intl.NumberFormat('fr-FR').format(Number.isFinite(n) ? n : 0);
};

// Montant réutilisable : le chiffre hérite de la taille du contexte, la devise
// reste toujours petite (8–9 px) et le bloc ne se coupe jamais à la ligne.
function Montant({ valeur, className = '' }) {
  return (
    <span className={`compta-montant-val${className ? ` ${className}` : ''}`}>
      <span className="compta-montant-nombre">{fmtMontant(valeur)}</span>
      <span className="compta-montant-devise">FCFA</span>
    </span>
  );
}

const fmtTailleFichier = (octets) => {
  const n = Number(octets || 0);
  if (!Number.isFinite(n) || n <= 0) return '';
  if (n < 1024) return `${n} o`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1).replace('.', ',')} Ko`;
  return `${(n / (1024 * 1024)).toFixed(2).replace('.', ',')} Mo`;
};

const FULL_ACCESS_ROLES = ['admin', 'manager', 'rc', 'conformite'];

const fmtDate = (value) => {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString('fr-FR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
};

const fmtDateJour = (value) => {
  if (!value) return '—';
  const d = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleDateString('fr-FR');
};

const todayISO = () => {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};

const firstDayOfMonthISO = () => {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-01`;
};

const ESPECE_TYPE_LABELS = { RENTREE: 'Rentrée', SORTIE: 'Sortie' };
const ESPECE_MODE_LABELS = { ESPECES: 'Espèces', BANQUE: 'Banque', CHEQUE: 'Chèque' };
const ESPECE_MODE_ICONS = { ESPECES: '💵', BANQUE: '🏦', CHEQUE: '🧾' };
const ESPECE_MODES = [
  { value: 'ESPECES', label: 'Espèces', icon: '💵' },
  { value: 'BANQUE', label: 'Banque', icon: '🏦' },
  { value: 'CHEQUE', label: 'Chèque', icon: '🧾' },
];
const ESPECE_STATUT_LABELS = {
  BROUILLON: 'Brouillon',
  VALIDE: 'Validé',
  ANNULEE: 'Annulée',
  APPROUVEE: 'Approuvée',
};
const ESPECE_AUDIT_LABELS = {
  CREATE: 'Création',
  UPDATE: 'Modification',
  VALIDATE: 'Validation',
  CANCEL: 'Annulation',
  ADMIN_OVERRIDE: 'Override admin',
};

const JOURNEE_STATUT_LABELS = {
  EN_ATTENTE: 'En attente',
  APPROUVEE: 'Approuvée',
  APPROUVEE_ECART: 'Approuvée avec écart',
  REJETEE: 'Rejetée',
};
const JOURNEE_STATUT_CLASSES = {
  EN_ATTENTE: 'compta-badge-orange',
  APPROUVEE: 'compta-badge-vert',
  APPROUVEE_ECART: 'compta-badge-bleu',
  REJETEE: 'compta-badge-rouge',
};
const JOURNEE_AUDIT_LABELS = {
  CREATE: 'Déclaration',
  UPDATE: 'Correction du solde',
  VALIDATE: 'Validation',
  REOPEN: 'Réouverture',
  ADMIN_OVERRIDE: 'Override admin',
};

const AUDIT_TABLE_LABELS = {
  compta_especes: 'Opérations espèces',
  compta_journees: 'Journées superviseur',
  compta_caisse_soldes_initiaux: 'Soldes initiaux caisse',
  compta_caisse_mouvements: 'Mouvements de caisse',
};
const AUDIT_ACTION_LABELS = {
  CREATE: 'Création',
  UPDATE: 'Modification',
  VALIDATE: 'Validation',
  CANCEL: 'Annulation',
  ADMIN_OVERRIDE: 'Override admin',
  REOPEN: 'Réouverture',
};
const auditActionClass = (action) => {
  if (action === 'CREATE') return 'compta-badge-vert';
  if (action === 'CANCEL') return 'compta-badge-rouge';
  if (action === 'VALIDATE' || action === 'ADMIN_OVERRIDE') return 'compta-badge-orange';
  if (action === 'REOPEN') return 'compta-badge-bleu';
  return 'compta-badge-gris';
};

const resumeValeurAudit = (value) => {
  if (value === null || value === undefined) return '—';
  if (typeof value !== 'object') return String(value);
  const keys = Object.keys(value);
  if (keys.length === 0) return '—';
  const importants = [
    'statut', 'type', 'montant', 'solde_uv', 'solde_declare',
    'solde_especes', 'ecart', 'motif', 'motif_rouverture', 'date',
    'operation', 'journee_id', 'espece_id', 'pdv_id',
  ];
  const parts = [];
  importants.forEach((k) => {
    if (value[k] !== undefined && value[k] !== null && value[k] !== '') {
      parts.push(`${k}=${value[k]}`);
    }
  });
  if (parts.length === 0) {
    keys.slice(0, 6).forEach((k) => {
      const v = value[k];
      parts.push(`${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`);
    });
  }
  const texte = parts.join(' · ');
  return texte.length > 160 ? `${texte.slice(0, 157)}…` : texte;
};

const statutBadgeClass = (statut) => {
  if (statut === 'VALIDE') return 'compta-badge-vert';
  if (statut === 'BROUILLON') return 'compta-badge-orange';
  if (statut === 'APPROUVEE') return 'compta-badge-bleu';
  return 'compta-badge-gris';
};

const apiError = (err) => {
  const detail = err?.response?.data?.detail;
  if (!detail) return err?.message || 'Erreur inconnue';
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => d?.msg || JSON.stringify(d)).join(' ; ');
  }
  if (typeof detail === 'object') {
    return detail.message || JSON.stringify(detail);
  }
  return String(detail);
};

const STAT_ICONS = {
  rouge: '⚠️',
  vert: '✅',
  orange: '💰',
  bleu: 'ℹ️',
};

function Stat({ label, value, tone, sub, icon }) {
  const icone = icon || STAT_ICONS[tone] || '📊';
  return (
    <div className={`compta-stat${tone ? ` tone-${tone}` : ''}`}>
      <div className="compta-stat-top">
        <span className="label">{label}</span>
        <span className="compta-stat-icon" aria-hidden="true">{icone}</span>
      </div>
      <span className={`value${tone ? ` ${tone}` : ''}`}>{value}</span>
      {sub ? <span className="sub">{sub}</span> : null}
    </div>
  );
}

function ComptaState({
  type = 'empty',
  icon,
  title,
  message,
  onRetry,
  retryLabel = 'Réessayer',
}) {
  const icons = { loading: '⏳', empty: '📭', error: '⚠️' };
  return (
    <div className={`compta-state compta-state-${type}`} role="status">
      <div className="compta-state-icon" aria-hidden="true">{icon || icons[type]}</div>
      {title ? <div className="compta-state-title">{title}</div> : null}
      {message ? <p className="compta-state-message">{message}</p> : null}
      {onRetry ? (
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={onRetry}
          disabled={type === 'loading'}
        >
          {type === 'loading' ? 'Chargement…' : retryLabel}
        </button>
      ) : null}
    </div>
  );
}

function BadgeCouleur({ couleur }) {
  const cls = couleur === 'ROUGE'
    ? 'compta-badge-rouge'
    : couleur === 'VERT'
      ? 'compta-badge-vert'
      : 'compta-badge-gris';
  const label = couleur === 'ROUGE' ? 'Créance' : couleur === 'VERT' ? 'Reliquat' : 'Équilibré';
  return <span className={`compta-badge ${cls}`}>{couleur} · {label}</span>;
}

// ─────────────────────────────────────────────────────────────────────────────
// Page
// ─────────────────────────────────────────────────────────────────────────────

export default function ComptabilitePage() {
  const [activeTab, setActiveTab] = useState('dashboard');
  const [importOuvert, setImportOuvert] = useState(false);
  const { user } = useAuthStore();
  const queryClient = useQueryClient();
  const [refreshing, setRefreshing] = useState(false);
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const canValidate = ['gestionnaire', ...FULL_ACCESS_ROLES].includes(role);
  const isAdmin = role === 'admin';
  const canAudit = FULL_ACCESS_ROLES.includes(role);

  const tabs = [
    { id: 'dashboard', label: 'Tableau de bord', icon: '📊' },
    { id: 'transactions', label: 'Transactions UV', icon: '📋' },
    { id: 'soldes', label: 'Soldes PDV', icon: '💰' },
    { id: 'especes', label: 'Rentrées / Sorties', icon: '💵' },
    { id: 'tresorerie', label: 'Trésorerie', icon: '🏦' },
    { id: 'inconnus', label: 'Numéros à rattacher', icon: '⚠️' },
    ...(canValidate ? [{ id: 'validation', label: 'Validation', icon: '✅' }] : []),
    { id: 'rapports', label: 'Rapports', icon: '📈' },
    ...(canAudit ? [{ id: 'audit', label: "Journal d'audit", icon: '📜' }] : []),
  ];

  const actualiser = async () => {
    setRefreshing(true);
    try {
      await queryClient.invalidateQueries({
        predicate: (query) => {
          const key = Array.isArray(query.queryKey)
            ? query.queryKey[0]
            : query.queryKey;
          return typeof key === 'string' && key.startsWith('compta-');
        },
      });
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="compta-page">
      <div className="compta-header">
        <div className="compta-header-text">
          <h1>Comptabilité</h1>
          <p>Relevés UV des PDV — import Excel, transactions, soldes, opérations espèces, trésorerie des gestionnaires et numéros à rattacher</p>
        </div>
        <div className="compta-header-actions">
          <button
            type="button"
            className="btn compta-import-btn"
            onClick={() => setImportOuvert(true)}
          >
            <span aria-hidden="true">📥</span> Importer un relevé
          </button>
          <button
            type="button"
            className="btn btn-ghost compta-refresh-btn"
            onClick={actualiser}
            disabled={refreshing}
          >
            <span aria-hidden="true">🔄</span>
            {refreshing ? 'Actualisation…' : 'Actualiser'}
          </button>
        </div>
      </div>

      <div className="compta-tabs" role="tablist" aria-label="Sections de la comptabilité">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={activeTab === t.id}
            className={`compta-tab ${activeTab === t.id ? 'active' : ''}`}
            onClick={() => setActiveTab(t.id)}
          >
            <span className="compta-tab-icon" aria-hidden="true">{t.icon}</span>
            <span>{t.label}</span>
          </button>
        ))}
      </div>

      {activeTab === 'dashboard' && <DashboardTab />}
      {activeTab === 'transactions' && <TransactionsTab />}
      {activeTab === 'soldes' && <SoldesTab />}
      {activeTab === 'especes' && <EspecesTab />}
      {activeTab === 'tresorerie' && <TresorerieTab />}
      {activeTab === 'inconnus' && <InconnusTab />}
      {activeTab === 'validation' && canValidate && <ValidationTab />}
      {activeTab === 'rapports' && <RapportsTab />}
      {activeTab === 'audit' && canAudit && <AuditTab />}

      {importOuvert && (
        <div className="compta-modal-overlay" onClick={() => setImportOuvert(false)}>
          <div className="compta-modal compta-import-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Importer un relevé">
            <div className="compta-modal-head">
              <div>
                <span className="compta-import-eyebrow">📥 Import</span>
                <h2>Importer un relevé UV</h2>
                <p>Choisissez le gestionnaire, déposez le fichier Excel, vérifiez l’aperçu puis confirmez.</p>
              </div>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setImportOuvert(false)}>✕ Fermer</button>
            </div>
            <div className="compta-import-modal-body" onClick={(e) => e.stopPropagation()}>
              <ImportTab />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Légende explicative d'onglet (mémorisée par onglet dans le navigateur)
// ─────────────────────────────────────────────────────────────────────────────

function Legende({ titre, texte, puces, onglet }) {
  const cle = `compta_legende_${onglet}`;
  const [visible, setVisible] = useState(() => {
    try {
      return window.localStorage.getItem(cle) !== '1';
    } catch (e) {
      return true;
    }
  });

  const fermer = () => {
    setVisible(false);
    try {
      window.localStorage.setItem(cle, '1');
    } catch (e) {
      // Stockage indisponible : la légende reste masquée pour cette visite.
    }
  };

  if (!visible) return null;

  return (
    <div className="compta-legende" role="note" aria-label={`Légende : ${titre}`}>
      <span className="compta-legende-icone" aria-hidden="true">💡</span>
      <div className="compta-legende-corps">
        <strong className="compta-legende-titre">{titre}</strong>
        {texte && <p className="compta-legende-texte">{texte}</p>}
        {Array.isArray(puces) && puces.length > 0 && (
          <ul className="compta-legende-puces">
            {puces.map((puce, index) => (
              <li key={index}>{puce}</li>
            ))}
          </ul>
        )}
      </div>
      <button
        type="button"
        className="compta-legende-fermer"
        onClick={fermer}
        aria-label={`Masquer la légende ${titre}`}
        title="Masquer la légende"
      >
        ✕
      </button>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Import
// ─────────────────────────────────────────────────────────────────────────────

function ImportTab() {
  const { user } = useAuthStore();
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const peutChoisirGestionnaire = ['admin', 'manager', 'rc'].includes(role);
  const estGestionnaire = role === 'gestionnaire';
  const [gestionnaireId, setGestionnaireId] = useState('');
  const [file, setFile] = useState(null);
  const [apercu, setApercu] = useState(null);
  const [result, setResult] = useState(null);
  const [remplacer, setRemplacer] = useState(false);
  const [loading, setLoading] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState(null);
  const [inputKey, setInputKey] = useState(0);
  const [dragActive, setDragActive] = useState(false);

  const { data: importsData, refetch: refetchImports } = useQuery(
    ['compta-imports'],
    async () => {
      const { data } = await api.get('/compta/imports');
      return data;
    },
    { refetchOnWindowFocus: false },
  );

  const { data: gestionnairesData, isLoading: gestionnairesLoading } = useQuery(
    ['compta-gestionnaires'],
    async () => {
      const { data } = await api.get('/compta/gestionnaires');
      return data;
    },
    {
      enabled: peutChoisirGestionnaire || estGestionnaire,
      refetchOnWindowFocus: false,
    },
  );

  const gestionnaires = Array.isArray(gestionnairesData) ? gestionnairesData : [];
  const gestionnaireSelectionne = gestionnaires.find(
    (g) => String(g.id) === String(gestionnaireId),
  );
  const gestionnaireManquant = (peutChoisirGestionnaire || estGestionnaire)
    && !gestionnaireId;

  useEffect(() => {
    if (!estGestionnaire || gestionnaireId) return;
    const self = Array.isArray(gestionnairesData) ? gestionnairesData[0] : null;
    if (self) setGestionnaireId(String(self.id));
  }, [estGestionnaire, gestionnaireId, gestionnairesData]);

  const imports = importsData?.items || [];
  const dernierParGestionnaire = importsData?.derniere_date_import_par_gestionnaire || [];

  const onGestionnaireChange = (value) => {
    setGestionnaireId(value);
    setApercu(null);
    setResult(null);
    setError(null);
  };

  const appliquerFichier = (f) => {
    setFile(f);
    setApercu(null);
    setResult(null);
    setError(null);
    setRemplacer(false);
  };

  const onFileChange = (e) => {
    appliquerFichier(e.target.files?.[0] || null);
  };

  const retirerFichier = () => {
    appliquerFichier(null);
    setInputKey((k) => k + 1);
  };

  const onDrop = (e) => {
    e.preventDefault();
    setDragActive(false);
    if (loading || confirming) return;
    const f = e.dataTransfer?.files?.[0] || null;
    if (!f) return;
    appliquerFichier(f);
    setInputKey((k) => k + 1);
  };

  const onDragOver = (e) => {
    e.preventDefault();
    if (!loading && !confirming) setDragActive(true);
  };

  const onDragLeave = (e) => {
    if (e.currentTarget.contains(e.relatedTarget)) return;
    setDragActive(false);
  };

  const analyser = async () => {
    if (!file) {
      setError('Sélectionnez d’abord un fichier Excel (.xlsx).');
      return;
    }
    if (gestionnaireManquant) {
      setError('Choisissez le gestionnaire concerné.');
      return;
    }
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      if ((peutChoisirGestionnaire || estGestionnaire) && gestionnaireId) {
        fd.append('gestionnaire_id', gestionnaireId);
      }
      const { data } = await api.post('/compta/import/apercu', fd);
      setApercu(data);
    } catch (e) {
      setApercu(null);
      setError(apiError(e));
    } finally {
      setLoading(false);
    }
  };

  const confirmer = async () => {
    if (!file || !apercu) return;
    if (gestionnaireManquant) {
      setError('Choisissez le gestionnaire concerné.');
      return;
    }
    setConfirming(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('mode', remplacer ? 'remplacer' : 'ajouter');
      if ((peutChoisirGestionnaire || estGestionnaire) && gestionnaireId) {
        fd.append('gestionnaire_id', gestionnaireId);
      }
      const { data } = await api.post('/compta/import/confirmer', fd);
      setResult(data);
      setApercu(null);
      setFile(null);
      setRemplacer(false);
      setInputKey((k) => k + 1);
      await refetchImports();
    } catch (e) {
      setError(apiError(e));
    } finally {
      setConfirming(false);
    }
  };

  const horsPerimetre = apercu?.nb_hors_perimetre || 0;
  const horsGestionnaire = apercu?.nb_hors_gestionnaire || 0;
  const nomGestionnaireApercu = apercu?.gestionnaire_nom
    || gestionnaireSelectionne?.nom_complet
    || '';

  return (
    <>
      <Legende
        onglet="import"
        titre="Comprendre l'import"
        texte="Déposez le relevé Excel du gestionnaire (colonnes Numéro, Date et Heure, Partie correspondante, Débit, Crédit). Débit = ENVOIE, Crédit = RETOUR, solde UV = ENVOIE − RETOUR. L'aperçu ne modifie rien ; la confirmation enregistre les lignes. Les numéros inconnus vont dans “Numéros à rattacher”."
      />
      <div className="compta-card">
        <h2>Importer un relevé UV (Excel)</h2>
        <p className="compta-hint">
          Colonnes attendues : <strong>Numéro</strong>, <strong>Date et Heure</strong>,{' '}
          <strong>Partie correspondante</strong> (n° PDV), <strong>Débit</strong> (ENVOIE),{' '}
          <strong>Crédit</strong> (RETOUR). Le solde UV = ENVOIE − RETOUR.
        </p>

        {(peutChoisirGestionnaire || estGestionnaire) && (
          <div className="compta-import-manager">
            <div className="compta-field">
              <label htmlFor="compta-import-gestionnaire">Gestionnaire concerné</label>
              {peutChoisirGestionnaire ? (
                <div className="compta-select-wrap">
                  <select
                    id="compta-import-gestionnaire"
                    className="compta-select"
                    value={gestionnaireId}
                    onChange={(e) => onGestionnaireChange(e.target.value)}
                    disabled={loading || confirming || gestionnairesLoading}
                    aria-label="Gestionnaire concerné"
                  >
                    <option value="">
                      {gestionnairesLoading
                        ? 'Chargement des gestionnaires…'
                        : '— Choisir un gestionnaire —'}
                    </option>
                    {gestionnaires.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.nom_complet || g.email}
                        {g.nb_pdv ? ` · ${g.nb_pdv} PDV` : ''}
                      </option>
                    ))}
                  </select>
                  <span className="compta-select-chevron" aria-hidden="true" />
                </div>
              ) : (
                <input
                  type="text"
                  className="compta-input"
                  readOnly
                  disabled
                  value={
                    gestionnaireSelectionne?.nom_complet
                    || `${user?.prenom || ''} ${user?.nom || ''}`.trim()
                    || user?.email
                    || ''
                  }
                />
              )}
              {peutChoisirGestionnaire && gestionnairesLoading && (
                <span className="compta-hint">Chargement des gestionnaires…</span>
              )}
              {peutChoisirGestionnaire && !gestionnairesLoading && gestionnaires.length === 0 && (
                <span className="compta-hint">
                  Aucun gestionnaire actif n’est disponible.
                </span>
              )}
              {gestionnaireSelectionne && (
                <span className="compta-hint">
                  {gestionnaireSelectionne.nb_pdv ?? 0} PDV
                  {' · '}
                  dernier import : {fmtDate(gestionnaireSelectionne.derniere_date_import)}
                </span>
              )}
            </div>
          </div>
        )}

        <div
          className={`compta-dropzone${dragActive ? ' is-dragover' : ''}${file ? ' has-file' : ''}${loading || confirming ? ' is-disabled' : ''}`}
          onDragOver={onDragOver}
          onDragLeave={onDragLeave}
          onDrop={onDrop}
        >
          <input
            key={inputKey}
            id="compta-import-file"
            type="file"
            accept=".xlsx,.xlsm"
            className="compta-dropzone-input"
            onChange={onFileChange}
            disabled={loading || confirming}
          />
          <label htmlFor="compta-import-file" className="compta-dropzone-label">
            <span className="compta-dropzone-icon" aria-hidden="true">📄</span>
            {file ? (
              <>
                <span className="compta-dropzone-filename">{file.name}</span>
                <span className="compta-dropzone-filesize">
                  {fmtTailleFichier(file.size)
                    ? `${fmtTailleFichier(file.size)} · `
                    : ''}
                  Cliquez pour remplacer le fichier
                </span>
              </>
            ) : (
              <>
                <span className="compta-dropzone-title">
                  Glissez votre fichier Excel ici ou cliquez pour choisir
                </span>
                <span className="compta-dropzone-sub">
                  Formats acceptés : .xlsx, .xlsm
                </span>
              </>
            )}
          </label>
          {file && (
            <button
              type="button"
              className="compta-dropzone-remove"
              onClick={retirerFichier}
              disabled={loading || confirming}
            >
              ✕ Retirer
            </button>
          )}
        </div>

        <div className="compta-actions compta-import-actions">
          <button
            type="button"
            className="btn compta-btn-secondary"
            onClick={analyser}
            disabled={loading || !file || confirming}
          >
            {loading ? 'Analyse…' : 'Analyser'}
          </button>
        </div>

        {error && (
          <div className="compta-error">
            <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
            <span>{error}</span>
          </div>
        )}

        {result && (
          <div className="compta-success">
            <span className="compta-alert-icon" aria-hidden="true">✅</span>
            <span>
              Import #{result.import_id} enregistré ({result.mode}) :{' '}
              {result.nb_valides} ligne(s) valide(s), {result.nb_doublons} doublon(s),{' '}
              {result.nb_inconnus} inconnu(s), {result.nb_remplacees} remplacée(s).
              {result.nb_erreurs > 0 && ` ${result.nb_erreurs} ligne(s) en erreur ignorée(s).`}
              {result.gestionnaire_nom ? ` · Gestionnaire : ${result.gestionnaire_nom}.` : ''}
            </span>
          </div>
        )}

        {apercu && (
          <>
            <div className="compta-import-target">
              <span className="compta-import-target-label">Gestionnaire concerné</span>
              <span className="compta-import-target-value">
                {nomGestionnaireApercu || '—'}
              </span>
            </div>

            {apercu.deja_importe && (
              <div className="compta-warning">
                <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
                <span>
                  Ce fichier a déjà été importé
                  {apercu.import_existant_id ? ` (import #${apercu.import_existant_id})` : ''}.
                  Cochez « Remplacer l’import du jour » pour le réimporter.
                </span>
              </div>
            )}

            <div className="compta-grid">
              <Stat label="Lignes du fichier" value={fmtMontant(apercu.nb_lignes)} icon="📄" />
              <Stat label="Valides" value={fmtMontant(apercu.nb_valides)} tone="vert" icon="✅" />
              <Stat label="Doublons" value={fmtMontant(apercu.nb_doublons)} tone="orange" icon="🔁" />
              <Stat label="Inconnus" value={fmtMontant(apercu.nb_inconnus)} tone="rouge" icon="❓" />
              <Stat
                label="Hors gestionnaire"
                value={fmtMontant(horsGestionnaire)}
                tone={horsGestionnaire > 0 ? 'orange' : 'vert'}
                icon="👤"
              />
              <Stat label="Erreurs" value={fmtMontant(apercu.nb_erreurs)} tone="rouge" icon="⚠️" />
              {horsPerimetre > 0 && (
                <Stat label="Hors périmètre" value={fmtMontant(horsPerimetre)} tone="rouge" />
              )}
            </div>

            <div className="compta-period-band">
              <span className="compta-period-icon" aria-hidden="true">🗓️</span>
              <span className="compta-period-label">Période</span>
              <span className="compta-period-dates">
                <strong>{fmtDate(apercu.periode_debut)}</strong>
                <span className="compta-period-arrow" aria-hidden="true">→</span>
                <strong>{fmtDate(apercu.periode_fin)}</strong>
              </span>
              {apercu.hash ? (
                <span className="compta-period-hash">
                  hash {apercu.hash.slice(0, 12)}…
                </span>
              ) : null}
            </div>

            {horsPerimetre > 0 && (
              <div className="compta-error">
                <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
                <span>
                  {horsPerimetre} ligne(s) concernent des PDV hors de votre périmètre.
                  L’import sera refusé : corrigez le fichier avant de confirmer.
                </span>
              </div>
            )}

            {horsGestionnaire > 0 && (
              <div className="compta-warning">
                <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
                <span>
                  <strong>{horsGestionnaire} ligne(s)</strong> du fichier concernent des PDV qui
                  ne sont pas rattachés à{' '}
                  <strong>{nomGestionnaireApercu || 'ce gestionnaire'}</strong>.
                  Vérifiez le gestionnaire choisi avant de confirmer.
                </span>
              </div>
            )}

            <div className="compta-actions compta-preview-actions">
              <label className="compta-check">
                <input
                  type="checkbox"
                  checked={remplacer}
                  onChange={(e) => setRemplacer(e.target.checked)}
                  disabled={confirming}
                />
                <span>Remplacer l’import du jour</span>
              </label>
              <button
                type="button"
                className="btn btn-primary compta-btn-confirm"
                onClick={confirmer}
                disabled={confirming || horsPerimetre > 0 || gestionnaireManquant}
                title={gestionnaireManquant ? 'Choisissez le gestionnaire concerné' : undefined}
              >
                {confirming ? 'Enregistrement…' : 'Confirmer l’import'}
              </button>
            </div>

            {apercu.exemples?.length > 0 && (
              <div className="compta-import-section">
                <h3>5 exemples de lignes</h3>
                <ul className="compta-import-examples">
                  {apercu.exemples.map((ex) => (
                    <li
                      className="compta-exemple-row"
                      key={`${ex.ligne}-${ex.numero_pdv}-${ex.date_heure}`}
                    >
                      <span className="compta-exemple-ligne">#{ex.ligne}</span>
                      <div className="compta-exemple-pdv">
                        <span className="compta-exemple-pdvnum">{ex.numero_pdv}</span>
                        <span className="compta-exemple-pdvnom">
                          {ex.pdv_nom || (ex.statut === 'INCONNU' ? 'Numéro inconnu' : '—')}
                        </span>
                        <span className="compta-exemple-date">
                          {ex.numero !== null && ex.numero !== undefined
                            ? `N° ${ex.numero} · `
                            : ''}
                          {fmtDate(ex.date_heure)}
                        </span>
                      </div>
                      <div className="compta-exemple-montants">
                        <span className="compta-exemple-montant">
                          <small>Envoie</small>
                          <strong>{fmtMontant(ex.envoie)}</strong>
                        </span>
                        <span className="compta-exemple-montant">
                          <small>Retour</small>
                          <strong>{fmtMontant(ex.retour)}</strong>
                        </span>
                        <span className="compta-exemple-montant compta-exemple-solde">
                          <small>Solde UV</small>
                          <strong>{fmtMontant(ex.solde_uv)}</strong>
                        </span>
                      </div>
                      <span className={`compta-badge ${ex.statut === 'INCONNU' ? 'compta-badge-rouge' : ex.statut === 'DOUBLON' ? 'compta-badge-orange' : 'compta-badge-vert'}`}>
                        {ex.statut}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {apercu.inconnus?.length > 0 && (
              <div className="compta-import-section">
                <h3>Numéros de PDV inconnus (quarantaine)</h3>
                <p className="compta-hint">
                  Ces lignes ne sont pas ignorées : elles sont stockées en quarantaine et
                  n’entrent dans les soldes qu’après rattachement à un PDV.
                </p>
                <ul className="compta-inconnus-list">
                  {apercu.inconnus.map((inc) => (
                    <li className="compta-inconnu-row" key={inc.numero}>
                      <span className="compta-inconnu-num">{inc.numero}</span>
                      <span className="compta-inconnu-meta">
                        {inc.nb_lignes} ligne(s) · {fmtDate(inc.periode_debut)} →{' '}
                        {fmtDate(inc.periode_fin)}
                      </span>
                      <span className="compta-inconnu-amount">
                        <small>Envoie</small>
                        <strong>{fmtMontant(inc.total_envoie)}</strong>
                      </span>
                      <span className="compta-inconnu-amount">
                        <small>Retour</small>
                        <strong>{fmtMontant(inc.total_retour)}</strong>
                      </span>
                      <span className="compta-inconnu-amount">
                        <small>Solde UV</small>
                        <strong>{fmtMontant(inc.solde_uv)}</strong>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {apercu.erreurs?.length > 0 && (
              <div className="compta-import-section">
                <h3>Lignes en erreur ({apercu.nb_erreurs})</h3>
                <ul className="compta-erreurs">
                  {apercu.erreurs.slice(0, 50).map((msg, i) => (
                    <li key={`err-${i}`}>{msg}</li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </div>

      <div className="compta-card">
        <div className="compta-card-head">
          <h2>Historique des imports</h2>
          {imports.length > 0 && (
            <span className="compta-hint compta-card-head-meta">
              {imports.length} import(s) enregistré(s)
            </span>
          )}
        </div>
        {dernierParGestionnaire.length > 0 && (
          <div className="compta-last-imports">
            <span className="compta-last-imports-label">
              Dernier import par gestionnaire
            </span>
            <div className="compta-last-imports-chips">
              {dernierParGestionnaire.map((d) => (
                <span
                  className="compta-last-import-chip"
                  key={`${d.gestionnaire_id}-${d.derniere_date_import}`}
                >
                  <strong>{d.gestionnaire_nom || `#${d.gestionnaire_id}`}</strong>
                  <span>{fmtDate(d.derniere_date_import)}</span>
                </span>
              ))}
            </div>
          </div>
        )}
        {imports.length === 0 ? (
          <ComptaState
            type="empty"
            icon="📥"
            title="Aucun import enregistré"
            message="Les relevés Excel importés apparaîtront ici."
          />
        ) : (
          <div className="compta-import-history">
            {imports.map((imp) => (
              <article className="compta-import-history-item" key={imp.id}>
                <div className="compta-import-history-top">
                  <span className="compta-import-history-file">
                    <span className="compta-import-history-fileicon" aria-hidden="true">📄</span>
                    <span className="compta-import-history-filename">
                      {imp.fichier_nom || '—'}
                    </span>
                  </span>
                  <span className={`compta-badge ${imp.statut === 'ERREUR' ? 'compta-badge-rouge' : imp.statut === 'REMPLACE' ? 'compta-badge-orange' : 'compta-badge-vert'}`}>
                    {imp.statut}
                  </span>
                </div>
                <div className="compta-import-history-meta">
                  <span><span aria-hidden="true">🗓️</span> {fmtDate(imp.date_import)}</span>
                  <span>
                    <span aria-hidden="true">👤</span>{' '}
                    {imp.gestionnaire_nom || imp.created_by_nom || '—'}
                  </span>
                  <span>
                    Période {imp.periode_debut ? fmtDate(imp.periode_debut) : '—'}
                    {imp.periode_fin ? ` → ${fmtDate(imp.periode_fin)}` : ''}
                  </span>
                </div>
                <div className="compta-import-history-counts">
                  <span className="compta-count-chip">
                    Lignes <strong>{fmtMontant(imp.nb_lignes)}</strong>
                  </span>
                  <span className="compta-count-chip">
                    Doublons <strong>{fmtMontant(imp.nb_doublons)}</strong>
                  </span>
                  <span className="compta-count-chip">
                    Inconnus <strong>{fmtMontant(imp.nb_inconnus)}</strong>
                  </span>
                  <span className="compta-count-chip">
                    Remplacées <strong>{fmtMontant(imp.nb_remplacees)}</strong>
                  </span>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Transactions UV
// ─────────────────────────────────────────────────────────────────────────────

function TransactionsTab() {
  const [q, setQ] = useState('');
  const [sens, setSens] = useState('');
  const [depuis, setDepuis] = useState('');
  const [jusquA, setJusquA] = useState('');
  const [page, setPage] = useState(0);

  useEffect(() => {
    setPage(0);
  }, [q, sens, depuis, jusquA]);

  const { data: last } = useQuery(
    ['compta-derniere-transaction'],
    async () => {
      const { data } = await api.get('/compta/derniere-transaction');
      return data;
    },
    { refetchOnWindowFocus: false },
  );

  const {
    data, isLoading, isFetching, error, refetch,
  } = useQuery(
    ['compta-lignes', q, sens, depuis, jusquA, page],
    async () => {
      const params = { skip: page * 50, limit: 50 };
      if (q.trim()) params.q = q.trim();
      if (sens) params.sens = sens;
      if (depuis) params.depuis = depuis;
      if (jusquA) params.jusqu_a = jusquA;
      const res = await api.get('/compta/lignes', { params });
      return res.data;
    },
    { keepPreviousData: true, refetchOnWindowFocus: false },
  );

  const items = data?.items || [];
  const count = data?.count || 0;
  const totalPages = Math.max(1, Math.ceil(count / 50));

  const reinitialiserFiltres = () => {
    setQ('');
    setSens('');
    setDepuis('');
    setJusquA('');
  };

  return (
    <div className="compta-card compta-tx-card">
      <Legende
        onglet="transactions"
        titre="Comprendre les transactions UV"
        texte="Toutes les lignes des relevés importés, de la plus récente à la plus ancienne. Le bandeau indique la dernière transaction enregistrée : c'est là que la prochaine importation doit reprendre."
      />
      <div className="compta-last-tx">
        <span className="compta-last-tx-icon" aria-hidden="true">↔</span>
        <div className="compta-last-tx-body">
          <span className="compta-last-tx-label">Dernière transaction</span>
          {last ? (
            <div className="compta-last-tx-line">
              <strong className="compta-last-tx-date">{fmtDate(last.date_heure)}</strong>
              <span className="compta-last-tx-badge">PDV {last.numero_pdv}</span>
              {last.pdv_nom ? (
                <span className="compta-last-tx-nom">{last.pdv_nom}</span>
              ) : null}
              {last.importe_par ? (
                <span className="compta-last-tx-nom" style={{ opacity: 0.75 }}>
                  · importée par {last.importe_par}{last.date_import ? ` le ${fmtDate(last.date_import)}` : ''}
                </span>
              ) : null}
            </div>
          ) : (
            <span className="compta-last-tx-empty">
              Aucune transaction UV enregistrée
            </span>
          )}
        </div>
      </div>

      <div className="compta-filter-bar">
        <div className="compta-field compta-field-search">
          <label htmlFor="compta-tx-search">Recherche (n° PDV ou nom)</label>
          <div className="compta-input-wrap">
            <span className="compta-input-icon" aria-hidden="true">🔍</span>
            <input
              id="compta-tx-search"
              type="text"
              className="compta-input"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Ex. 1234 ou Kiosque…"
            />
          </div>
        </div>
        <div className="compta-field compta-field-sens">
          <label htmlFor="compta-tx-sens">Sens</label>
          <div className="compta-select-wrap">
            <select
              id="compta-tx-sens"
              className="compta-select"
              value={sens}
              onChange={(e) => setSens(e.target.value)}
            >
              <option value="">Tous</option>
              <option value="ENVOIE">ENVOIE (débit)</option>
              <option value="RETOUR">RETOUR (crédit)</option>
            </select>
            <span className="compta-select-chevron" aria-hidden="true" />
          </div>
        </div>
        <div className="compta-field compta-field-date">
          <label htmlFor="compta-tx-depuis">Depuis</label>
          <input
            id="compta-tx-depuis"
            type="date"
            className="compta-input compta-input-date"
            value={depuis}
            onChange={(e) => setDepuis(e.target.value)}
          />
        </div>
        <div className="compta-field compta-field-date">
          <label htmlFor="compta-tx-jusqua">Jusqu’à</label>
          <input
            id="compta-tx-jusqua"
            type="date"
            className="compta-input compta-input-date"
            value={jusquA}
            onChange={(e) => setJusquA(e.target.value)}
          />
        </div>
        <button
          type="button"
          className="compta-btn-reset"
          onClick={reinitialiserFiltres}
          disabled={!q && !sens && !depuis && !jusquA}
        >
          <span aria-hidden="true">↺</span>
          Réinitialiser
        </button>
      </div>

      {error && (
        <ComptaState
          type="error"
          title="Impossible de charger les transactions"
          message={apiError(error)}
          onRetry={() => refetch()}
        />
      )}

      {isLoading ? (
        <ComptaState
          type="loading"
          title="Chargement des transactions…"
          message="Récupération des lignes UV."
        />
      ) : items.length === 0 ? (
        <ComptaState
          type="empty"
          icon="📋"
          title="Aucune transaction UV"
          message="Aucune ligne ne correspond à ces filtres."
          onRetry={() => refetch()}
        />
      ) : (
        <div className="table-wrapper compta-table-wrap">
          <table className="compta-table compta-table-tx">
            <thead>
              <tr>
                <th>Date et heure</th>
                <th>N° PDV</th>
                <th>PDV</th>
                <th className="compta-th-right">Envoie</th>
                <th className="compta-th-right">Retour</th>
                <th className="compta-th-right">Solde UV</th>
                <th>Gestionnaire</th>
                <th>Superviseur</th>
                <th>Zone</th>
              </tr>
            </thead>
            <tbody>
              {items.map((l) => (
                <tr key={l.id}>
                  <td className="compta-nowrap">{fmtDate(l.date_heure)}</td>
                  <td className="compta-tx-pdvnum">{l.numero_pdv}</td>
                  <td>{l.pdv_nom || '—'}</td>
                  <td className="compta-montant compta-tx-montant">
                    {Number(l.envoie) > 0 ? (
                      <span className="compta-tx-amount">
                        <span className="compta-badge compta-badge-envoie">ENVOIE</span>
                        <strong>{fmtMontant(l.envoie)}</strong>
                      </span>
                    ) : (
                      <span className="compta-muted">—</span>
                    )}
                  </td>
                  <td className="compta-montant compta-tx-montant">
                    {Number(l.retour) > 0 ? (
                      <span className="compta-tx-amount">
                        <span className="compta-badge compta-badge-retour">RETOUR</span>
                        <strong>{fmtMontant(l.retour)}</strong>
                      </span>
                    ) : (
                      <span className="compta-muted">—</span>
                    )}
                  </td>
                  <td className="compta-montant compta-tx-montant">
                    <span className="compta-tx-solde">{fmtMontant(l.solde_uv)}</span>
                  </td>
                  <td>{l.gestionnaire || '—'}</td>
                  <td>{l.superviseur || '—'}</td>
                  <td>{l.zone || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="compta-pagination compta-pagination-modern">
        {isFetching && !isLoading && (
          <span className="compta-pagination-updating">Mise à jour…</span>
        )}
        <span className="compta-pagination-count">{count} ligne(s)</span>
        <span className="compta-pagination-pages">
          Page {page + 1} / {totalPages}
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm compta-pagination-btn"
          onClick={() => setPage((p) => Math.max(0, p - 1))}
          disabled={page <= 0}
        >
          ← Précédent
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm compta-pagination-btn"
          onClick={() => setPage((p) => p + 1)}
          disabled={page + 1 >= totalPages}
        >
          Suivant →
        </button>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Soldes PDV
// ─────────────────────────────────────────────────────────────────────────────

function SoldesTab() {
  const { user } = useAuthStore();
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const estGestionnaire = role === 'gestionnaire';
  const estSuperviseur = role === 'superviseur';
  const monNom = `${user?.prenom || ''} ${user?.nom || ''}`.trim()
    || user?.email
    || '';

  const gestionnaireDefaut = estGestionnaire ? monNom : '';
  const superviseurDefaut = estSuperviseur ? monNom : '';

  const [gestionnaire, setGestionnaire] = useState(gestionnaireDefaut);
  const [superviseur, setSuperviseur] = useState(superviseurDefaut);
  const [etat, setEtat] = useState('');
  const [search, setSearch] = useState('');
  const [selectedPdv, setSelectedPdv] = useState(null);
  const [fichePdv, setFichePdv] = useState(null);

  // Le périmètre imposé (gestionnaire / superviseur connecté) reste toujours
  // synchronisé avec le compte connecté.
  useEffect(() => {
    setGestionnaire(gestionnaireDefaut);
    setSuperviseur(superviseurDefaut);
  }, [gestionnaireDefaut, superviseurDefaut]);

  const filtresQuery = useQuery(
    ['compta-dashboard-filtres'],
    async () => {
      const { data: res } = await api.get('/compta/dashboard/filtres');
      return res;
    },
    { refetchOnWindowFocus: false, staleTime: 60000 },
  );

  const {
    data, isLoading, isFetching, error, refetch,
  } = useQuery(
    ['compta-soldes', gestionnaire, superviseur, etat],
    async () => {
      const params = {};
      if (gestionnaire) params.gestionnaire = gestionnaire;
      if (superviseur) params.superviseur = superviseur;
      if (etat) params.etat = etat;
      const { data: res } = await api.get('/compta/soldes', { params });
      return res;
    },
    { refetchOnWindowFocus: false, keepPreviousData: true },
  );

  const gestionnairesDispos = useMemo(() => {
    const base = [...(filtresQuery.data?.gestionnaires || [])];
    if (
      estGestionnaire
      && gestionnaireDefaut
      && !base.some((g) => g.nom_complet === gestionnaireDefaut)
    ) {
      base.unshift({ id: user?.id ?? null, nom_complet: gestionnaireDefaut });
    }
    return base;
  }, [filtresQuery.data, estGestionnaire, gestionnaireDefaut, user?.id]);

  const superviseursDispos = useMemo(() => {
    const vus = new Set();
    const base = [];
    for (const s of filtresQuery.data?.superviseurs || []) {
      if (gestionnaire && !memesNomsCompta(s.gestionnaire, gestionnaire)) continue;
      const cle = normNomCompta(s.nom);
      if (vus.has(cle)) continue;
      vus.add(cle);
      base.push(s);
    }
    if (
      estSuperviseur
      && superviseurDefaut
      && !base.some((s) => s.nom === superviseurDefaut)
    ) {
      base.unshift({ nom: superviseurDefaut, gestionnaire: gestionnaire || null });
    }
    return base;
  }, [filtresQuery.data, gestionnaire, estSuperviseur, superviseurDefaut]);

  // Si le superviseur sélectionné sort du périmètre du gestionnaire choisi,
  // on revient sur « Tous les superviseurs ».
  useEffect(() => {
    if (!superviseur || estSuperviseur || !filtresQuery.data) return;
    const encoreDispo = superviseursDispos.some(
      (s) => memesNomsCompta(s.nom, superviseur),
    );
    if (!encoreDispo) setSuperviseur('');
  }, [superviseur, estSuperviseur, filtresQuery.data, superviseursDispos]);

  const changerGestionnaire = (value) => {
    setGestionnaire(value);
    if (!estSuperviseur) setSuperviseur('');
  };

  const etatLabel = etat === 'CREANCE'
    ? 'Créance'
    : etat === 'RELIQUAT'
      ? 'Reliquat'
      : etat === 'OK'
        ? 'OK / Équilibré'
        : '';

  const filtresServeurActifs = Boolean(etat)
    || Boolean(gestionnaire && gestionnaire !== gestionnaireDefaut)
    || Boolean(superviseur && superviseur !== superviseurDefaut);

  const filtresParDefaut = gestionnaire === gestionnaireDefaut
    && superviseur === superviseurDefaut
    && etat === ''
    && search === '';

  const reinitialiser = () => {
    setGestionnaire(gestionnaireDefaut);
    setSuperviseur(superviseurDefaut);
    setEtat('');
    setSearch('');
  };

  const items = data?.items || [];
  const term = search.trim().toLowerCase();

  const filtered = useMemo(() => {
    if (term.length < 2) return items;
    return items.filter((it) => [
      it.numero_pdv,
      it.pdv_nom,
      it.zone,
      it.superviseur,
      it.gestionnaire,
    ].some((v) => String(v || '').toLowerCase().includes(term)));
  }, [items, term]);

  return (
    <>
      <Legende
        onglet="soldes"
        titre="Comprendre les soldes PDV"
        texte="Position de chaque PDV : total des envoies et retours UV, rentrées et sorties espèces, puis solde = (envoie + sorties) − (entrées + retour). Rouge = le PDV nous doit (créance), vert = nous lui devons (reliquat), gris = équilibré. Les jours de créance indiquent depuis combien de temps la dernière activité n'a pas bougé."
      />
      <div className="compta-card">
        <div className="compta-head-row">
          <div>
            <h2 style={{ margin: 0 }}>Soldes PDV</h2>
            <p className="compta-hint" style={{ margin: '4px 0 0' }}>
              Triés par solde décroissant (créances d’abord). Solde = (envoie + sorties) − (entrées + retour).
            </p>
          </div>
          <input
            type="text"
            className="compta-search-input"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Rechercher (2 chiffres ou plus) : n° PDV…"
          />
        </div>

        {search.trim().length === 1 && (
          <div className="compta-hint">Saisissez au moins 2 chiffres pour filtrer.</div>
        )}

        <div className="compta-dash-filters">
          <div className="compta-dash-filter-field">
            <label htmlFor="compta-soldes-gestionnaire">Gestionnaire</label>
            <div className="compta-select-wrap">
              <select
                id="compta-soldes-gestionnaire"
                className="compta-select"
                value={gestionnaire}
                onChange={(e) => changerGestionnaire(e.target.value)}
                disabled={estGestionnaire}
                aria-label="Filtrer par gestionnaire"
              >
                {!estGestionnaire && (
                  <option value="">Tous les gestionnaires</option>
                )}
                {estGestionnaire && gestionnaire === '' && (
                  <option value="">{monNom || 'Mon périmètre'}</option>
                )}
                {gestionnaire
                  && !gestionnairesDispos.some((g) => g.nom_complet === gestionnaire) && (
                    <option value={gestionnaire}>{gestionnaire}</option>
                  )}
                {gestionnairesDispos.map((g, index) => (
                  <option
                    key={`${g.id ?? 'nom'}-${g.nom_complet}-${index}`}
                    value={g.nom_complet}
                  >
                    {g.nom_complet}
                  </option>
                ))}
              </select>
              <span className="compta-select-chevron" aria-hidden="true" />
            </div>
          </div>
          <div className="compta-dash-filter-field">
            <label htmlFor="compta-soldes-superviseur">Superviseur</label>
            <div className="compta-select-wrap">
              <select
                id="compta-soldes-superviseur"
                className="compta-select"
                value={superviseur}
                onChange={(e) => setSuperviseur(e.target.value)}
                disabled={estSuperviseur}
                aria-label="Filtrer par superviseur"
              >
                {!estSuperviseur && (
                  <option value="">Tous les superviseurs</option>
                )}
                {estSuperviseur && superviseur === '' && (
                  <option value="">{monNom || 'Mon périmètre'}</option>
                )}
                {superviseur
                  && !superviseursDispos.some((s) => s.nom === superviseur) && (
                    <option value={superviseur}>{superviseur}</option>
                  )}
                {superviseursDispos.map((s, index) => (
                  <option key={`${s.nom}-${index}`} value={s.nom}>
                    {s.nom}
                  </option>
                ))}
              </select>
              <span className="compta-select-chevron" aria-hidden="true" />
            </div>
          </div>
          <div className="compta-dash-filter-field">
            <label htmlFor="compta-soldes-etat">État</label>
            <div className="compta-select-wrap">
              <select
                id="compta-soldes-etat"
                className="compta-select"
                value={etat}
                onChange={(e) => setEtat(e.target.value)}
                aria-label="Filtrer par état du solde"
              >
                <option value="">Tous</option>
                <option value="CREANCE">Créance</option>
                <option value="RELIQUAT">Reliquat</option>
                <option value="OK">OK / Équilibré</option>
              </select>
              <span className="compta-select-chevron" aria-hidden="true" />
            </div>
          </div>
        </div>

        <div className="compta-dash-perimetre">
          <span className="compta-dash-perimetre-text">
            <span aria-hidden="true">🎯</span>{' '}
            <strong>
              {`Périmètre : ${gestionnaire || 'Tous les gestionnaires'} / ${superviseur || 'Tous les superviseurs'}${etatLabel ? ` / ${etatLabel}` : ''}`}
            </strong>
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm compta-dash-reset"
            onClick={reinitialiser}
            disabled={filtresParDefaut}
          >
            <span aria-hidden="true">↺</span>{' '}Réinitialiser
          </button>
        </div>

        {filtresQuery.error && (
          <div className="compta-dash-filter-error" role="status">
            ⚠️ Listes de filtres indisponibles : {apiError(filtresQuery.error)}
          </div>
        )}

        {error && (
          <ComptaState
            type="error"
            title="Impossible de charger les soldes"
            message={apiError(error)}
            onRetry={() => refetch()}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement des soldes…"
            message="Calcul des soldes par PDV."
          />
        ) : filtered.length === 0 ? (
          <ComptaState
            type="empty"
            icon="💰"
            title={
              items.length === 0 && !filtresServeurActifs
                ? 'Aucun PDV dans votre périmètre'
                : 'Aucun résultat'
            }
            message={
              items.length === 0 && !filtresServeurActifs
                ? 'Aucun point de vente n’est rattaché à votre périmètre.'
                : 'Aucun PDV ne correspond à ces filtres.'
            }
            onRetry={() => refetch()}
          />
        ) : (
          <>
            <p className="compta-hint">
              {filtered.length} PDV affiché(s){term.length >= 2 ? ` sur ${items.length}` : ''}.
              {isFetching && (
                <span className="compta-pagination-updating"> Mise à jour…</span>
              )}
            </p>
            <div className="table-wrapper">
              <table className="compta-table-soldes">
                <thead>
                  <tr>
                    <th>PDV</th>
                    <th className="compta-th-right">Total envoie</th>
                    <th className="compta-th-right">Total retour</th>
                    <th className="compta-th-right" title="Rentrées espèces">Entrées</th>
                    <th className="compta-th-right" title="Sorties espèces">Sorties</th>
                    <th className="compta-th-right">Solde</th>
                    <th>Couleur/état</th>
                    <th>Ancienneté</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((it) => {
                    const solde = it.solde !== undefined && it.solde !== null
                      ? Number(it.solde)
                      : Number(it.solde_uv || 0);
                    const soldeClass = it.couleur === 'ROUGE'
                      ? 'is-rouge'
                      : it.couleur === 'VERT'
                        ? 'is-vert'
                        : 'is-gris';
                    return (
                      <tr key={it.pdv_id} onClick={() => setFichePdv(it)} style={{ cursor: 'pointer' }}
                        title="Cliquer pour voir la fiche du PDV">
                        <td>
                          <button
                            type="button"
                            className="compta-pdv-link"
                            onClick={(e) => { e.stopPropagation(); setFichePdv(it); }}
                            title={`Voir la fiche du PDV ${it.numero_pdv}`}
                          >
                            {it.numero_pdv}
                          </button>
                        </td>
                        <td className="compta-montant"><Montant valeur={it.total_envoie} /></td>
                        <td className="compta-montant"><Montant valeur={it.total_retour} /></td>
                        <td className="compta-montant"><Montant valeur={it.total_entrees} /></td>
                        <td className="compta-montant"><Montant valeur={it.total_sorties} /></td>
                        <td className={`compta-montant compta-solde-cell ${soldeClass}`}>
                          <Montant valeur={solde} />
                        </td>
                        <td><BadgeCouleur couleur={it.couleur} /></td>
                        <td style={{ whiteSpace: 'nowrap' }}>
                          {it.jours_creance === null || it.jours_creance === undefined
                            ? '—'
                            : `${it.jours_creance} j`}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-sm compta-btn-mouv"
                            onClick={(e) => { e.stopPropagation(); setSelectedPdv(it); }}
                          >
                            ↔ Mouvements
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      {fichePdv && (
        <FichePdvModal pdv={fichePdv} onClose={() => setFichePdv(null)} />
      )}
      {selectedPdv && (
        <MouvementsModal pdv={selectedPdv} onClose={() => setSelectedPdv(null)} />
      )}
    </>
  );
}

const mouvementMeta = (m) => {
  if (m.categorie === 'ESPECES') {
    if (m.type === 'RENTREE') {
      return {
        label: 'RENTRÉE',
        icon: '🟢',
        cls: 'is-rentree',
        badge: 'compta-badge-vert',
      };
    }
    return {
      label: 'SORTIE',
      icon: '🔴',
      cls: 'is-sortie',
      badge: 'compta-badge-rouge',
    };
  }
  if (m.sens === 'RETOUR') {
    return {
      label: 'UV RETOUR',
      icon: '🟪',
      cls: 'is-uv-retour',
      badge: 'compta-badge-uv-retour',
    };
  }
  return {
    label: 'UV ENVOIE',
    icon: '🟦',
    cls: 'is-uv-envoie',
    badge: 'compta-badge-uv-envoie',
  };
};

function FichePdvModal({ pdv, onClose }) {
  const { data, isLoading, error } = useQuery(
    ['compta-mouvements', pdv.pdv_id, 'fiche'],
    async () => {
      const { data: res } = await api.get(`/compta/pdv/${pdv.pdv_id}/mouvements`);
      return res;
    },
    { refetchOnWindowFocus: false },
  );

  const info = data || {};
  const numero = info.numero || info.numero_pdv || pdv.numero_pdv;
  const nom = info.nom || info.pdv_nom || pdv.pdv_nom;
  const solde = info.solde !== undefined && info.solde !== null
    ? Number(info.solde)
    : (pdv.solde !== undefined && pdv.solde !== null
      ? Number(pdv.solde)
      : Number(pdv.solde_uv || 0));
  const couleur = solde > 0 ? 'ROUGE' : solde < 0 ? 'VERT' : 'GRIS';
  const tone = solde > 0 ? 'rouge' : solde < 0 ? 'vert' : '';
  const items = info.items || [];
  const champs = [
    ['Numéro', numero],
    ['Nom', nom],
    ['Type', info.type || info.type_pdv || pdv.type],
    ['Zone', info.zone || pdv.zone],
    ['Sous-zone', info.sous_zone || pdv.sous_zone],
    ['Quartier', info.quartier || pdv.quartier],
    ['Superviseur', info.superviseur || pdv.superviseur],
    ['Gestionnaire', info.gestionnaire || pdv.gestionnaire],
    ['Gérant', info.nom_gerant],
    ['Téléphone', info.telephone],
    ['Statut', info.statut],
  ];

  return (
    <div className="compta-modal-overlay" onClick={onClose}>
      <div
        className="compta-modal compta-fiche-modal"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="compta-modal-head">
          <div>
            <span className="compta-fiche-eyebrow">Fiche PDV</span>
            <h2>PDV {numero} — {nom || '—'}</h2>
            <p>Informations du point de vente et position comptable</p>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            ✕ Fermer
          </button>
        </div>

        {error && (
          <ComptaState
            type="error"
            title="Impossible de charger la fiche PDV"
            message={apiError(error)}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement de la fiche…"
            message="Récupération des informations et mouvements du PDV."
          />
        ) : (
          <>
            <section className="compta-fiche-section">
              <h3 className="compta-fiche-section-title">Informations du PDV</h3>
              <div className="compta-fiche-info-grid">
                {champs.map(([label, value]) => (
                  <div key={label} className="compta-fiche-info-item">
                    <span className="compta-fiche-info-label">{label}</span>
                    <span className="compta-fiche-info-value">{value || '—'}</span>
                  </div>
                ))}
              </div>
            </section>

            <section className="compta-fiche-section">
              <h3 className="compta-fiche-section-title">Détails comptables</h3>
              <div className="compta-grid">
                <Stat label="Total envoie" value={<Montant valeur={info.total_envoie} />} icon="📤" />
                <Stat label="Total retour" value={<Montant valeur={info.total_retour} />} icon="📥" />
                <Stat label="Entrées" value={<Montant valeur={info.total_entrees} />} icon="🟢" />
                <Stat label="Sorties" value={<Montant valeur={info.total_sorties} />} icon="🔴" />
                <Stat label="Solde" value={<Montant valeur={solde} />} tone={tone} />
              </div>
              <div className="compta-fiche-meta">
                <span className="compta-chip">
                  Lignes UV : {fmtMontant(info.nb_lignes_uv ?? pdv.nb_lignes)}
                </span>
                <span className="compta-chip">
                  Opérations espèces : {fmtMontant(info.nb_operations_especes ?? pdv.nb_operations_especes)}
                </span>
                <span className="compta-chip">
                  Dernière activité : {fmtDate(
                    info.derniere_activite
                    || info.derniere_date_heure
                    || pdv.derniere_activite
                    || pdv.derniere_date_heure,
                  )}
                </span>
                <BadgeCouleur couleur={couleur} />
              </div>
            </section>

            <div className="compta-fiche-hint">
              💡 L’historique complet des mouvements (UV + espèces, filtrable par date) s’ouvre avec le bouton
              <b> « Mouvements » </b> de la ligne du PDV.
            </div>
          </>
        )}
      </div>
    </div>
  );
}

const MOUV_FILTER_LABELS = {
  ENVOIE: 'Total envoie',
  RETOUR: 'Total retour',
  RENTREE: 'Entrées',
  SORTIE: 'Sorties',
};

// Une ligne UV est ENVOIE ou RETOUR (sens) ; une ligne espèces est RENTREE ou SORTIE (type).
const mouvementFilterKey = (m) => String((m.categorie === 'ESPECES' ? (m.type || m.sens) : (m.sens || m.type)) || '').toUpperCase();

function MouvementsModal({ pdv, onClose }) {
  const [depuis, setDepuis] = useState('');
  const [jusquA, setJusquA] = useState('');
  const [typeFilter, setTypeFilter] = useState(null);

  const {
    data, isLoading, error, isFetching,
  } = useQuery(
    ['compta-mouvements', pdv.pdv_id, depuis, jusquA],
    async () => {
      const params = {};
      if (depuis) params.depuis = depuis;
      if (jusquA) params.jusqu_a = jusquA;
      const { data: res } = await api.get(`/compta/pdv/${pdv.pdv_id}/mouvements`, { params });
      return res;
    },
    { keepPreviousData: true, refetchOnWindowFocus: false },
  );

  const items = data?.items || [];
  const solde = data?.solde !== undefined && data?.solde !== null
    ? Number(data.solde)
    : Number(data?.solde_uv || 0);
  const tone = solde > 0 ? 'rouge' : solde < 0 ? 'vert' : '';
  const hasFilter = Boolean(depuis || jusquA);

  // Filtrage par type côté client uniquement : les KPI restent calculés par
  // l'API sur la période de dates (ils ne dépendent pas de typeFilter).
  const filteredItems = typeFilter
    ? items.filter((m) => mouvementFilterKey(m) === typeFilter)
    : items;

  // La colonne « N° reçu » n'a de sens que pour les opérations en espèces.
  const afficherRecu = typeFilter === 'RENTREE' || typeFilter === 'SORTIE';
  const voirEnvoie = !typeFilter || typeFilter === 'ENVOIE';
  const voirRetour = !typeFilter || typeFilter === 'RETOUR';
  const voirEntree = !typeFilter || typeFilter === 'RENTREE';
  const voirSortie = !typeFilter || typeFilter === 'SORTIE';
  const voirEspecesCols = !typeFilter || typeFilter === 'RENTREE' || typeFilter === 'SORTIE';

  const reinitialiser = () => {
    setDepuis('');
    setJusquA('');
  };

  const basculerFiltre = (key) => {
    if (key === 'SOLDE') {
      setTypeFilter(null);
      return;
    }
    setTypeFilter((prev) => (prev === key ? null : key));
  };

  const kpis = [
    { key: 'ENVOIE', label: 'Total envoie', icon: '📤', value: data?.total_envoie, tone: '' },
    { key: 'RETOUR', label: 'Total retour', icon: '📥', value: data?.total_retour, tone: '' },
    { key: 'RENTREE', label: 'Entrées', icon: '🟢', value: data?.total_entrees, tone: '' },
    { key: 'SORTIE', label: 'Sorties', icon: '🔴', value: data?.total_sorties, tone: '' },
    { key: 'SOLDE', label: 'Solde', icon: '⚖️', value: solde, tone },
  ];

  const emptyMessage = items.length === 0
    ? (hasFilter
      ? 'Aucun mouvement ne correspond à ces dates.'
      : 'Ce PDV n’a aucune ligne UV ni opération espèces validée.')
    : 'Aucune ligne ne correspond au filtre sélectionné. Utilisez « Tous » pour afficher tous les mouvements.';

  return (
    <div className="compta-modal-overlay" onClick={onClose}>
      <div className="compta-modal compta-mouvements-modal" onClick={(e) => e.stopPropagation()}>
        <div className="compta-modal-head">
          <div>
            <span className="compta-mouv-eyebrow">↔ Mouvements</span>
            <h2>Mouvements — PDV {data?.numero_pdv || pdv.numero_pdv}</h2>
            <p>{data?.pdv_nom || pdv.pdv_nom}{data?.zone ? ` · ${data.zone}` : ''}</p>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            ✕ Fermer
          </button>
        </div>

        <div className="compta-filter-bar">
          <div className="compta-field compta-field-date">
            <label htmlFor="compta-mv-depuis">Depuis</label>
            <input
              id="compta-mv-depuis"
              type="date"
              className="compta-input compta-input-date"
              value={depuis}
              onChange={(e) => setDepuis(e.target.value)}
            />
          </div>
          <div className="compta-field compta-field-date">
            <label htmlFor="compta-mv-jusqua">Jusqu’à</label>
            <input
              id="compta-mv-jusqua"
              type="date"
              className="compta-input compta-input-date"
              value={jusquA}
              onChange={(e) => setJusquA(e.target.value)}
            />
          </div>
          <button
            type="button"
            className="compta-btn-reset"
            onClick={reinitialiser}
            disabled={!hasFilter}
          >
            ↺ Réinitialiser
          </button>
        </div>

        {error && (
          <ComptaState
            type="error"
            title="Impossible de charger les mouvements"
            message={apiError(error)}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement des mouvements…"
            message="Récupération des lignes UV et des opérations espèces."
          />
        ) : (
          <>
            <div className="compta-grid compta-mv-kpis">
              {kpis.map((kpi) => {
                const isSolde = kpi.key === 'SOLDE';
                const active = isSolde ? !typeFilter : typeFilter === kpi.key;
                return (
                  <button
                    key={kpi.key}
                    type="button"
                    className={`compta-stat compta-mv-kpi${active ? (isSolde ? ' is-all' : ' is-active') : ''}`}
                    onClick={() => basculerFiltre(kpi.key)}
                    title={isSolde
                      ? 'Afficher tous les mouvements'
                      : `Filtrer le tableau sur les lignes ${kpi.label.replace('Total ', '')}`}
                    aria-pressed={isSolde ? !typeFilter : active}
                  >
                    <div className="compta-stat-top">
                      <span className="label">{kpi.label}</span>
                      <span className="compta-stat-icon" aria-hidden="true">{kpi.icon}</span>
                    </div>
                    <span className={`value${kpi.tone ? ` ${kpi.tone}` : ''}`}>
                      <Montant valeur={kpi.value} />
                    </span>
                    {active && (
                      <span className={`compta-mv-kpi-badge${isSolde ? ' is-all' : ''}`}>
                        {isSolde ? 'Tous' : 'Filtre actif'}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            <div className="compta-mv-toolbar">
              <p className="compta-hint">
                {fmtMontant(filteredItems.length)} mouvement(s)
                {typeFilter ? ` affiché(s) sur ${fmtMontant(items.length)}` : ''}
                {hasFilter ? ' · période filtrée' : ''}
                {isFetching && !isLoading ? ' · mise à jour…' : ''}
                .
              </p>
              <div className="compta-mv-toolbar-actions">
                {typeFilter && (
                  <span className="compta-mv-active-chip">
                    Filtre : {MOUV_FILTER_LABELS[typeFilter]}
                  </span>
                )}
                <button
                  type="button"
                  className={`compta-mv-tous${typeFilter ? '' : ' is-active'}`}
                  onClick={() => setTypeFilter(null)}
                  disabled={!typeFilter}
                >
                  Tous
                </button>
              </div>
            </div>

            <>
              <div className="table-wrapper compta-mv-table-wrap">
                <table className="compta-mv-table">
                  <thead>
                    <tr>
                      <th>Date et heure</th>
                      <th>Type / Sens</th>
                      {voirEnvoie ? <th className="compta-mv-th-right">Envoie</th> : null}
                      {voirRetour ? <th className="compta-mv-th-right">Retour</th> : null}
                      {voirEntree ? <th className="compta-mv-th-right">Entrée</th> : null}
                      {voirSortie ? <th className="compta-mv-th-right">Sortie</th> : null}
                      <th>Auteur</th>
                      {afficherRecu ? <th>N° reçu</th> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {filteredItems.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="compta-mv-empty-cell">
                          <div className="compta-mv-empty-title">
                            {items.length === 0 ? 'Aucun mouvement' : 'Aucun mouvement pour ce filtre'}
                          </div>
                          <div className="compta-mv-empty-msg">{emptyMessage}</div>
                        </td>
                      </tr>
                    ) : null}
                    {filteredItems.map((m) => {
                      const meta = mouvementMeta(m);
                      const isEspece = m.categorie === 'ESPECES';
                      const montant = Number(m.montant || 0);
                      return (
                        <tr key={`${m.categorie}-${m.id}`}>
                          <td className="compta-mv-date">
                            {isEspece ? fmtDateJour(m.date) : fmtDate(m.date_heure || m.date)}
                          </td>
                          <td>
                            <span className={`compta-badge ${meta.badge}`}>
                              <span aria-hidden="true">{meta.icon}</span> {meta.label}
                            </span>
                          </td>
                          {voirEnvoie ? (
                            <td className="compta-mv-amount">
                              {!isEspece && Number(m.envoie || 0) > 0
                                ? <Montant valeur={m.envoie} />
                                : 0}
                            </td>
                          ) : null}
                          {voirRetour ? (
                            <td className="compta-mv-amount">
                              {!isEspece && Number(m.retour || 0) > 0
                                ? <Montant valeur={m.retour} />
                                : 0}
                            </td>
                          ) : null}
                          {voirEntree ? (
                            <td className="compta-mv-amount">
                              {isEspece && m.type === 'RENTREE'
                                ? <Montant valeur={montant} />
                                : 0}
                            </td>
                          ) : null}
                          {voirSortie ? (
                            <td className="compta-mv-amount">
                              {isEspece && m.type === 'SORTIE'
                                ? <Montant valeur={montant} />
                                : 0}
                            </td>
                          ) : null}

                          <td className="compta-mv-auteur">
                            {m.auteur || m.auteur_nom || '—'}
                          </td>
                          {afficherRecu ? (
                            <td className="compta-mv-recu">
                              {isEspece ? (m.num_recu || '—') : ''}
                            </td>
                          ) : null}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
            {data?.count > items.length && (
              <p className="compta-hint">
                500 derniers mouvements affichés sur {data.count}.
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Numéros à rattacher
// ─────────────────────────────────────────────────────────────────────────────

function InconnusTab() {
  const [attachGroup, setAttachGroup] = useState(null);

  const { data, isLoading, error, refetch } = useQuery(
    ['compta-inconnus'],
    async () => {
      const { data: res } = await api.get('/compta/numeros-inconnus', {
        params: { statut: 'A_RATTACHER', limit: 1000 },
      });
      return res;
    },
    { refetchOnWindowFocus: false },
  );

  const items = data?.items || [];

  const groups = useMemo(() => {
    const map = new Map();
    items.forEach((it) => {
      const key = it.numero || '—';
      let grp = map.get(key);
      if (!grp) {
        grp = {
          id: it.id,
          numero: key,
          nb_lignes: 0,
          total_envoie: 0,
          total_retour: 0,
          premiere: it.date_heure,
          derniere: it.date_heure,
        };
        map.set(key, grp);
      }
      grp.id = Math.min(grp.id, it.id);
      grp.nb_lignes += 1;
      grp.total_envoie += Number(it.envoie || 0);
      grp.total_retour += Number(it.retour || 0);
      if (it.date_heure && (!grp.premiere || it.date_heure < grp.premiere)) grp.premiere = it.date_heure;
      if (it.date_heure && (!grp.derniere || it.date_heure > grp.derniere)) grp.derniere = it.date_heure;
    });
    return Array.from(map.values());
  }, [items]);

  return (
    <>
      <Legende
        onglet="inconnus"
        titre="Comprendre les numéros à rattacher"
        texte="Ces numéros de PDV sont absents des référentiels : leurs lignes restent en quarantaine, hors des soldes UV, jusqu’à leur rattachement à un PDV existant. Le rattachement crée les lignes UV correspondantes et sort le numéro de la quarantaine."
      />
      <div className="compta-card">
        <h2>Numéros de PDV à rattacher</h2>
        <p className="compta-hint">
          Ces numéros ne correspondent à aucun PDV connu. Les lignes sont conservées en
          quarantaine et n’entrent pas dans les soldes tant qu’elles ne sont pas rattachées.
        </p>

        {error && (
          <ComptaState
            type="error"
            title="Impossible de charger les numéros inconnus"
            message={apiError(error)}
            onRetry={() => refetch()}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement des numéros inconnus…"
            message="Lecture de la quarantaine des numéros de PDV."
          />
        ) : groups.length === 0 ? (
          <ComptaState
            type="empty"
            icon="🎉"
            title="Aucun numéro inconnu à rattacher"
            message="Tous les numéros de PDV du relevé sont identifiés."
            onRetry={() => refetch()}
          />
        ) : (
          <div className="table-wrapper">
            <table>
              <thead>
                <tr>
                  <th>Numéro inconnu</th>
                  <th>Lignes</th>
                  <th>Total envoie</th>
                  <th>Total retour</th>
                  <th>Solde UV</th>
                  <th>Période</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {groups.map((grp) => (
                  <tr key={grp.numero}>
                    <td style={{ fontWeight: 700 }}>{grp.numero}</td>
                    <td>{grp.nb_lignes}</td>
                    <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(grp.total_envoie)}</td>
                    <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(grp.total_retour)}</td>
                    <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(grp.total_envoie - grp.total_retour)}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {fmtDate(grp.premiere)} → {fmtDate(grp.derniere)}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => setAttachGroup(grp)}
                      >
                        Rattacher
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {attachGroup && (
        <RattacherModal
          group={attachGroup}
          onClose={() => setAttachGroup(null)}
          onDone={() => {
            setAttachGroup(null);
            refetch();
          }}
        />
      )}
    </>
  );
}

function RattacherModal({ group, onClose, onDone }) {
  const [search, setSearch] = useState('');
  const [attachingId, setAttachingId] = useState(null);
  const [error, setError] = useState(null);

  const term = search.trim();

  const { data: pdvs, isFetching, error: queryError } = useQuery(
    ['compta-pdv-search', term],
    async () => {
      const { data } = await api.get('/pdvs', { params: { search: term, limit: 20 } });
      return data;
    },
    { enabled: term.length >= 2, refetchOnWindowFocus: false },
  );

  const results = Array.isArray(pdvs) ? pdvs : [];

  const rattacher = async (pdv) => {
    setAttachingId(pdv.id);
    setError(null);
    try {
      await api.post(`/compta/numeros-inconnus/${group.id}/rattacher`, { pdv_id: pdv.id });
      onDone();
    } catch (e) {
      setError(apiError(e));
    } finally {
      setAttachingId(null);
    }
  };

  return (
    <div className="compta-modal-overlay" onClick={onClose}>
      <div className="compta-modal narrow" onClick={(e) => e.stopPropagation()}>
        <div className="compta-modal-head">
          <div>
            <h2>Rattacher le numéro {group.numero}</h2>
            <p>
              {group.nb_lignes} ligne(s) en quarantaine · envoie{' '}
              <Montant valeur={group.total_envoie} /> · retour{' '}
              <Montant valeur={group.total_retour} />
            </p>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            ✕ Fermer
          </button>
        </div>

        <div className="field" style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <label style={{ fontSize: 11, color: 'var(--text-muted)' }}>
            Rechercher un PDV (2 chiffres ou plus)
          </label>
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="N° PDV ou nom du PDV…"
            autoFocus
          />
        </div>

        {error && <div className="compta-error">{error}</div>}
        {queryError && <div className="compta-error">{apiError(queryError)}</div>}

        {term.length < 2 ? (
          <div className="compta-hint" style={{ marginTop: 12 }}>
            Saisissez au moins 2 chiffres pour rechercher un PDV.
          </div>
        ) : isFetching ? (
          <div className="compta-muted" style={{ marginTop: 12 }}>Recherche…</div>
        ) : results.length === 0 ? (
          <div className="compta-muted" style={{ marginTop: 12 }}>Aucun PDV trouvé.</div>
        ) : (
          <div className="compta-result-list">
            {results.map((p) => (
              <button
                key={p.id}
                type="button"
                className="compta-result-item"
                disabled={attachingId !== null}
                onClick={() => rattacher(p)}
              >
                <span>
                  <span className="nom">{p.numero_pdv} — {p.nom}</span>
                  <br />
                  <span className="meta">
                    {[p.zone, p.quartier, p.superviseur].filter(Boolean).join(' · ') || '—'}
                  </span>
                </span>
                <span className="meta">
                  {attachingId === p.id ? 'Rattachement…' : 'Sélectionner →'}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Bloc superviseur : déclaration du solde du jour
// ─────────────────────────────────────────────────────────────────────────────

function DeclarationSoldeJour() {
  const [dateJour, setDateJour] = useState(todayISO());
  const [solde, setSolde] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);

  const enregistrer = async () => {
    setError(null);
    setSuccess(null);
    if (!dateJour) {
      setError('La date est obligatoire.');
      return;
    }
    const valeur = Number(solde);
    if (
      solde === ''
      || !Number.isFinite(valeur)
      || !Number.isInteger(valeur)
      || valeur < 0
    ) {
      setError('Le solde déclaré doit être un entier FCFA supérieur ou égal à 0.');
      return;
    }
    setSaving(true);
    try {
      await api.post('/compta/journees/declarer', {
        date: dateJour,
        solde_declare: valeur,
      });
      setSuccess('Solde du jour enregistré.');
      setSolde('');
    } catch (e) {
      setError(apiError(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="compta-card compta-declare-card">
      <h2>Déclarer mon solde du jour</h2>
      <p className="compta-hint" style={{ marginTop: 0 }}>
        Saisissez le solde espèces que vous avez compté en fin de journée. Le gestionnaire
        l’utilisera pour rapprocher la journée.
      </p>
      {error && <div className="compta-error">{error}</div>}
      {success && <div className="compta-success">{success}</div>}
      <div className="compta-form-grid">
        <div className="field">
          <label>Date</label>
          <input
            type="date"
            value={dateJour}
            onChange={(e) => setDateJour(e.target.value)}
          />
        </div>
        <div className="field">
          <label>Solde déclaré (FCFA)</label>
          <input
            type="number"
            min="0"
            step="1"
            inputMode="numeric"
            value={solde}
            onChange={(e) => setSolde(e.target.value)}
            placeholder="Ex. 250000"
          />
        </div>
      </div>
      <div className="compta-actions">
        <button
          type="button"
          className="btn btn-primary"
          onClick={enregistrer}
          disabled={saving}
        >
          {saving ? 'Enregistrement…' : 'Enregistrer'}
        </button>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Rentrées / Sorties (opérations espèces)
// ─────────────────────────────────────────────────────────────────────────────

function EspecesTab() {
  const { user } = useAuthStore();
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const isSuperviseur = role === 'superviseur';
  const [form, setForm] = useState({
    date: todayISO(),
    type: 'RENTREE',
    montant: '',
    mode: 'ESPECES',
    nom_banque: '',
    num_cheque: '',
    num_recu: '',
  });
  const [pdvSearch, setPdvSearch] = useState('');
  const [selectedPdv, setSelectedPdv] = useState(null);
  const [apercu, setApercu] = useState(null);
  const [editing, setEditing] = useState(null);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const [saving, setSaving] = useState(false);
  const [histo, setHisto] = useState(null);
  const [filters, setFilters] = useState({
    type: '',
    statut: '',
    depuis: '',
    jusquA: '',
    q: '',
  });
  const [page, setPage] = useState(0);

  const term = pdvSearch.trim();

  useEffect(() => {
    setPage(0);
  }, [filters.type, filters.statut, filters.depuis, filters.jusquA, filters.q]);

  const { data: pdvResults, isFetching: pdvFetching, error: pdvError } = useQuery(
    ['compta-espece-pdv-search', term],
    async () => {
      const { data } = await api.get('/pdvs', { params: { search: term, limit: 20 } });
      return data;
    },
    { enabled: term.length >= 2, refetchOnWindowFocus: false },
  );

  const { data: listData, isLoading, isFetching, error: listError, refetch } = useQuery(
    ['compta-especes', filters, page],
    async () => {
      const params = { skip: page * 50, limit: 50 };
      if (filters.type) params.type = filters.type;
      if (filters.statut) params.statut = filters.statut;
      if (filters.depuis) params.depuis = filters.depuis;
      if (filters.jusquA) params.jusqu_a = filters.jusquA;
      if (filters.q.trim()) params.q = filters.q.trim();
      const { data } = await api.get('/compta/especes', { params });
      return data;
    },
    { keepPreviousData: true, refetchOnWindowFocus: false },
  );

  const items = listData?.items || [];
  const count = listData?.count || 0;
  const totalPages = Math.max(1, Math.ceil(count / 50));

  const fallbackRentrees = items
    .filter((it) => it.type === 'RENTREE' && it.statut !== 'ANNULEE')
    .reduce((acc, it) => acc + Number(it.montant || 0), 0);
  const fallbackSorties = items
    .filter((it) => it.type === 'SORTIE' && it.statut !== 'ANNULEE')
    .reduce((acc, it) => acc + Number(it.montant || 0), 0);
  const totalRentrees = listData?.totaux?.total_rentrees ?? fallbackRentrees;
  const totalSorties = listData?.totaux?.total_sorties ?? fallbackSorties;
  const soldeEspeces = listData?.totaux?.solde_especes ?? (totalRentrees - totalSorties);

  const resetForm = () => {
    setForm({
      date: todayISO(),
      type: 'RENTREE',
      montant: '',
      mode: 'ESPECES',
      nom_banque: '',
      num_cheque: '',
      num_recu: '',
    });
    setSelectedPdv(null);
    setPdvSearch('');
  };

  const setFormField = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const setFilter = (key, value) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
  };

  const selectPdv = (p) => {
    setSelectedPdv(p);
    setPdvSearch('');
    setError(null);
  };

  const buildPayload = () => {
    if (!selectedPdv) return { error: 'Sélectionnez un PDV.' };
    if (!form.date) return { error: 'La date est obligatoire.' };
    const montantNum = Number(form.montant);
    if (
      form.montant === ''
      || !Number.isFinite(montantNum)
      || !Number.isInteger(montantNum)
      || montantNum <= 0
    ) {
      return { error: 'Le montant doit être un entier FCFA supérieur à 0.' };
    }
    if (form.mode === 'BANQUE' && !form.nom_banque.trim()) {
      return { error: 'Le nom de la banque est obligatoire pour un paiement par banque.' };
    }
    if (form.mode === 'CHEQUE' && !form.num_cheque.trim()) {
      return { error: 'Le numéro de chèque est obligatoire pour un paiement par chèque.' };
    }
    return {
      payload: {
        pdv_id: selectedPdv.id,
        date: form.date,
        type: form.type,
        montant: montantNum,
        mode: form.mode,
        nom_banque: form.mode === 'BANQUE' ? form.nom_banque.trim() : null,
        num_cheque: form.mode === 'CHEQUE' ? form.num_cheque.trim() : null,
        num_recu: form.num_recu.trim() || null,
      },
    };
  };

  const handleApercu = () => {
    const res = buildPayload();
    if (res.error) {
      setError(res.error);
      setSuccess(null);
      return;
    }
    setError(null);
    setSuccess(null);
    setApercu({ payload: res.payload, editingId: editing ? editing.id : null });
  };

  const handleConfirm = async () => {
    if (!apercu) return;
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      if (apercu.editingId) {
        await api.patch(`/compta/especes/${apercu.editingId}`, apercu.payload);
        setSuccess('Opération modifiée.');
      } else {
        const { data: created } = await api.post('/compta/especes', apercu.payload);
        try {
          await api.post(`/compta/especes/${created.id}/valider`);
          setSuccess('Opération enregistrée et validée.');
        } catch (valErr) {
          setSuccess(null);
          setError(
            `Opération enregistrée en brouillon, mais validation impossible : ${apiError(valErr)}`,
          );
        }
      }
      setApercu(null);
      setEditing(null);
      resetForm();
      refetch();
    } catch (e) {
      setError(apiError(e));
    } finally {
      setSaving(false);
    }
  };

  const startEdit = (it) => {
    if (!it.modifiable) return;
    setEditing(it);
    setApercu(null);
    setError(null);
    setSuccess(null);
    setPdvSearch('');
    setSelectedPdv({
      id: it.pdv_id,
      numero_pdv: it.pdv_numero,
      nom: it.pdv_nom,
      zone: it.zone,
      superviseur: it.superviseur,
      gestionnaire: it.gestionnaire,
    });
    setForm({
      date: it.date ? String(it.date).slice(0, 10) : todayISO(),
      type: it.type || 'RENTREE',
      montant: it.montant !== undefined && it.montant !== null ? String(it.montant) : '',
      mode: it.mode || 'ESPECES',
      nom_banque: it.nom_banque || '',
      num_cheque: it.num_cheque || '',
      num_recu: it.num_recu || '',
    });
    if (typeof window !== 'undefined' && window.scrollTo) {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  };

  const cancelEdit = () => {
    setEditing(null);
    setApercu(null);
    setError(null);
    setSuccess(null);
    resetForm();
  };

  const annulerOperation = async (it) => {
    if (!it.modifiable) return;
    const ok = window.confirm(
      `Annuler l'opération du ${fmtDateJour(it.date)} (${fmtMontant(it.montant)} FCFA) ?`,
    );
    if (!ok) return;
    setError(null);
    setSuccess(null);
    try {
      await api.delete(`/compta/especes/${it.id}`);
      setSuccess('Opération annulée.');
      if (editing && editing.id === it.id) {
        setEditing(null);
        setApercu(null);
        resetForm();
      }
      refetch();
    } catch (e) {
      setError(apiError(e));
    }
  };

  const validerOperation = async (it) => {
    setError(null);
    setSuccess(null);
    try {
      await api.post(`/compta/especes/${it.id}/valider`);
      setSuccess('Opération validée.');
      refetch();
    } catch (e) {
      setError(apiError(e));
    }
  };

  return (
    <>
      <Legende
        onglet="especes"
        titre="Comprendre les rentrées / sorties"
        texte="Saisie des espèces : Rentrée = argent qui entre dans notre caisse, Sortie = argent qui en sort. Choisissez le mode (espèces, banque, chèque) et le n° de reçu. Un aperçu s'affiche avant validation ; la modification reste possible 7 jours."
      />
      {isSuperviseur && <DeclarationSoldeJour />}
      <div className="compta-card compta-espece-form-card">
        <div className="compta-head-row">
          <div>
            <h2 className="compta-card-title">
              {editing
                ? `Modifier l’opération #${editing.id}`
                : 'Saisie d’une opération en espèces'}
            </h2>
            <p className="compta-hint compta-card-sub">
              Aperçu obligatoire avant enregistrement. Modification et annulation possibles
              pendant 7 jours après création.
            </p>
          </div>
          {editing && (
            <button type="button" className="btn compta-btn-secondary btn-sm" onClick={cancelEdit}>
              Annuler la modification
            </button>
          )}
        </div>

        {error && (
          <div className="compta-error">
            <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
            <span>{error}</span>
          </div>
        )}
        {success && (
          <div className="compta-success">
            <span className="compta-alert-icon" aria-hidden="true">✅</span>
            <span>{success}</span>
          </div>
        )}

        {apercu ? (
          <div className="compta-receipt">
            <div className="compta-receipt-head">
              <div>
                <span className="compta-receipt-eyebrow">Aperçu de l’opération</span>
                <h3 className="compta-receipt-title">
                  {apercu.editingId
                    ? `Modification de l’opération #${apercu.editingId}`
                    : 'Nouvelle opération'}
                </h3>
              </div>
              <span
                className={`compta-receipt-type ${
                  apercu.payload.type === 'RENTREE' ? 'is-rentree' : 'is-sortie'
                }`}
              >
                {ESPECE_TYPE_LABELS[apercu.payload.type] || apercu.payload.type}
              </span>
            </div>
            <div className="compta-receipt-amount">
              <Montant valeur={apercu.payload.montant} />
            </div>
            <dl className="compta-receipt-rows">
              <div className="compta-receipt-row">
                <dt>PDV</dt>
                <dd>
                  {selectedPdv ? `${selectedPdv.numero_pdv} — ${selectedPdv.nom}` : '—'}
                </dd>
              </div>
              <div className="compta-receipt-row">
                <dt>Date</dt>
                <dd>{fmtDateJour(apercu.payload.date)}</dd>
              </div>
              <div className="compta-receipt-row">
                <dt>Mode de paiement</dt>
                <dd>
                  {ESPECE_MODE_LABELS[apercu.payload.mode] || apercu.payload.mode}
                  {apercu.payload.mode === 'BANQUE' && apercu.payload.nom_banque
                    ? ` — ${apercu.payload.nom_banque}`
                    : ''}
                  {apercu.payload.mode === 'CHEQUE' && apercu.payload.num_cheque
                    ? ` — N° ${apercu.payload.num_cheque}`
                    : ''}
                </dd>
              </div>
              <div className="compta-receipt-row">
                <dt>N° de reçu</dt>
                <dd>{apercu.payload.num_recu || '—'}</dd>
              </div>
            </dl>
            <div className="compta-receipt-actions">
              <button
                type="button"
                className="btn btn-primary compta-btn-confirm"
                onClick={handleConfirm}
                disabled={saving}
              >
                {saving
                  ? 'Enregistrement…'
                  : apercu.editingId
                    ? 'Confirmer la modification'
                    : 'Confirmer et valider'}
              </button>
              <button
                type="button"
                className="btn compta-btn-secondary"
                onClick={() => setApercu(null)}
                disabled={saving}
              >
                Modifier
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="compta-espece-form-grid">
              <div className="compta-field compta-span-2">
                <label>Type d’opération</label>
                <div
                  className="compta-segmented compta-segmented-type"
                  role="group"
                  aria-label="Type d’opération"
                >
                  <button
                    type="button"
                    className={`compta-seg-btn compta-seg-rentree${form.type === 'RENTREE' ? ' is-active' : ''}`}
                    aria-pressed={form.type === 'RENTREE'}
                    onClick={() => setFormField('type', 'RENTREE')}
                  >
                    <span className="compta-seg-icon" aria-hidden="true">⬇️</span>
                    <span className="compta-seg-label">Rentrée</span>
                    <span className="compta-seg-sub">Entrée en caisse</span>
                  </button>
                  <button
                    type="button"
                    className={`compta-seg-btn compta-seg-sortie${form.type === 'SORTIE' ? ' is-active' : ''}`}
                    aria-pressed={form.type === 'SORTIE'}
                    onClick={() => setFormField('type', 'SORTIE')}
                  >
                    <span className="compta-seg-icon" aria-hidden="true">⬆️</span>
                    <span className="compta-seg-label">Sortie</span>
                    <span className="compta-seg-sub">Sortie de caisse</span>
                  </button>
                </div>
              </div>

              <div className="compta-field compta-span-2">
                <label>Mode de paiement</label>
                <div
                  className="compta-segmented compta-segmented-mode"
                  role="group"
                  aria-label="Mode de paiement"
                >
                  {ESPECE_MODES.map((m) => (
                    <button
                      key={m.value}
                      type="button"
                      className={`compta-seg-btn compta-seg-mode${form.mode === m.value ? ' is-active' : ''}`}
                      aria-pressed={form.mode === m.value}
                      onClick={() => setFormField('mode', m.value)}
                    >
                      <span className="compta-seg-icon" aria-hidden="true">{m.icon}</span>
                      <span className="compta-seg-label">{m.label}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="compta-field">
                <label htmlFor="compta-espece-date">Date</label>
                <input
                  id="compta-espece-date"
                  type="date"
                  className="compta-input compta-input-date"
                  value={form.date}
                  onChange={(e) => setFormField('date', e.target.value)}
                />
              </div>

              <div className="compta-field">
                <label htmlFor="compta-espece-montant">Montant (FCFA entier)</label>
                <div className="compta-amount-wrap">
                  <input
                    id="compta-espece-montant"
                    type="number"
                    min="1"
                    step="1"
                    inputMode="numeric"
                    className="compta-input compta-input-amount"
                    value={form.montant}
                    onChange={(e) => setFormField('montant', e.target.value)}
                    placeholder="Ex. 150000"
                  />
                  <span className="compta-amount-suffix" aria-hidden="true">FCFA</span>
                </div>
              </div>

              <div className="compta-field compta-span-2">
                <label htmlFor="compta-espece-pdv">PDV (recherche à partir de 2 chiffres)</label>
                {selectedPdv ? (
                  <div className="compta-pdv-selected">
                    <span className="compta-pdv-selected-info">
                      <span className="compta-pdv-num-badge">{selectedPdv.numero_pdv}</span>
                      <span className="compta-pdv-selected-nom">{selectedPdv.nom}</span>
                    </span>
                    <button
                      type="button"
                      className="btn compta-btn-secondary btn-sm"
                      onClick={() => {
                        setSelectedPdv(null);
                        setPdvSearch('');
                      }}
                    >
                      Changer
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="compta-input-wrap">
                      <span className="compta-input-icon" aria-hidden="true">🔍</span>
                      <input
                        id="compta-espece-pdv"
                        type="text"
                        className="compta-input"
                        value={pdvSearch}
                        onChange={(e) => setPdvSearch(e.target.value)}
                        placeholder="N° PDV ou nom du PDV…"
                        autoComplete="off"
                      />
                    </div>
                    {term.length > 0 && term.length < 2 && (
                      <div className="compta-field-note">
                        Saisissez au moins 2 caractères.
                      </div>
                    )}
                    {term.length >= 2 && pdvFetching && (
                      <div className="compta-field-note">Recherche…</div>
                    )}
                    {pdvError && (
                      <div className="compta-error">
                        <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
                        <span>{apiError(pdvError)}</span>
                      </div>
                    )}
                    {term.length >= 2 && !pdvFetching
                      && !pdvError
                      && (pdvResults || []).length === 0 && (
                        <div className="compta-field-note">Aucun PDV trouvé.</div>
                      )}
                    {(pdvResults || []).length > 0 && (
                      <div
                        className="compta-pdv-suggestions"
                        role="listbox"
                        aria-label="Suggestions de PDV"
                      >
                        {(pdvResults || []).map((p) => (
                          <button
                            key={p.id}
                            type="button"
                            className="compta-pdv-suggestion"
                            role="option"
                            aria-selected="false"
                            onClick={() => selectPdv(p)}
                          >
                            <span className="compta-pdv-suggestion-num">{p.numero_pdv}</span>
                            <span className="compta-pdv-suggestion-body">
                              <span className="compta-pdv-suggestion-nom">{p.nom}</span>
                              <span className="compta-pdv-suggestion-meta">
                                {[p.zone, p.quartier, p.superviseur]
                                  .filter(Boolean)
                                  .join(' · ') || '—'}
                              </span>
                            </span>
                            <span className="compta-pdv-suggestion-arrow" aria-hidden="true">→</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>

              <div className={`compta-field${form.mode === 'ESPECES' ? ' compta-span-2' : ''}`}>
                <label htmlFor="compta-espece-recu">N° de reçu</label>
                <input
                  id="compta-espece-recu"
                  type="text"
                  className="compta-input"
                  value={form.num_recu}
                  onChange={(e) => setFormField('num_recu', e.target.value)}
                  placeholder="Ex. REC-2025-001"
                />
              </div>

              {form.mode === 'BANQUE' && (
                <div className="compta-field compta-cond-field">
                  <label htmlFor="compta-espece-banque">Nom de la banque</label>
                  <input
                    id="compta-espece-banque"
                    type="text"
                    className="compta-input"
                    value={form.nom_banque}
                    onChange={(e) => setFormField('nom_banque', e.target.value)}
                    placeholder="Ex. BOA, Ecobank…"
                  />
                </div>
              )}

              {form.mode === 'CHEQUE' && (
                <div className="compta-field compta-cond-field">
                  <label htmlFor="compta-espece-cheque">N° du chèque</label>
                  <input
                    id="compta-espece-cheque"
                    type="text"
                    className="compta-input"
                    value={form.num_cheque}
                    onChange={(e) => setFormField('num_cheque', e.target.value)}
                    placeholder="Ex. 0023456"
                  />
                </div>
              )}
            </div>

            <div className="compta-actions compta-espece-actions">
              <button
                type="button"
                className="btn btn-primary compta-btn-confirm"
                onClick={handleApercu}
              >
                Aperçu
              </button>
            </div>
          </>
        )}
      </div>

      <div className="compta-card compta-espece-list-card">
        <div className="compta-head-row">
          <div>
            <h2 className="compta-card-title">Opérations espèces</h2>
            <p className="compta-hint compta-card-sub">
              Triées par date décroissante. Les opérations annulées ne sont pas comptées
              dans les totaux.
            </p>
          </div>
        </div>

        <div className="compta-totaux">
          <div className="compta-total compta-total-rentree">
            <span className="compta-total-label">Total rentrées</span>
            <span className="compta-total-value">
              <Montant valeur={totalRentrees} />
            </span>
          </div>
          <div className="compta-total compta-total-sortie">
            <span className="compta-total-label">Total sorties</span>
            <span className="compta-total-value">
              <Montant valeur={totalSorties} />
            </span>
          </div>
          <div className="compta-total compta-total-solde">
            <span className="compta-total-label">Solde espèces</span>
            <span className="compta-total-value">
              <Montant valeur={soldeEspeces} />
            </span>
          </div>
        </div>

        <div className="compta-filter-bar compta-espece-filter-bar">
          <div className="compta-field compta-field-sm">
            <label htmlFor="compta-espece-filter-type">Type</label>
            <div className="compta-select-wrap">
              <select
                id="compta-espece-filter-type"
                className="compta-select"
                value={filters.type}
                onChange={(e) => setFilter('type', e.target.value)}
              >
                <option value="">Tous</option>
                <option value="RENTREE">Rentrées</option>
                <option value="SORTIE">Sorties</option>
              </select>
              <span className="compta-select-chevron" aria-hidden="true" />
            </div>
          </div>
          <div className="compta-field compta-field-sm">
            <label htmlFor="compta-espece-filter-statut">Statut</label>
            <div className="compta-select-wrap">
              <select
                id="compta-espece-filter-statut"
                className="compta-select"
                value={filters.statut}
                onChange={(e) => setFilter('statut', e.target.value)}
              >
                <option value="">Tous</option>
                <option value="BROUILLON">Brouillon</option>
                <option value="VALIDE">Validé</option>
                <option value="ANNULEE">Annulée</option>
              </select>
              <span className="compta-select-chevron" aria-hidden="true" />
            </div>
          </div>
          <div className="compta-field compta-field-date">
            <label htmlFor="compta-espece-filter-depuis">Depuis</label>
            <input
              id="compta-espece-filter-depuis"
              type="date"
              className="compta-input compta-input-date"
              value={filters.depuis}
              onChange={(e) => setFilter('depuis', e.target.value)}
            />
          </div>
          <div className="compta-field compta-field-date">
            <label htmlFor="compta-espece-filter-jusqua">Jusqu’à</label>
            <input
              id="compta-espece-filter-jusqua"
              type="date"
              className="compta-input compta-input-date"
              value={filters.jusquA}
              onChange={(e) => setFilter('jusquA', e.target.value)}
            />
          </div>
          <div className="compta-field compta-field-search">
            <label htmlFor="compta-espece-filter-q">Recherche (PDV, reçu, banque, auteur)</label>
            <div className="compta-input-wrap">
              <span className="compta-input-icon" aria-hidden="true">🔍</span>
              <input
                id="compta-espece-filter-q"
                type="text"
                className="compta-input"
                value={filters.q}
                onChange={(e) => setFilter('q', e.target.value)}
                placeholder="Ex. 1234, REC-2025-001, BOA…"
              />
            </div>
          </div>
        </div>

        {listError && (
          <ComptaState
            type="error"
            title="Impossible de charger les opérations espèces"
            message={apiError(listError)}
            onRetry={() => refetch()}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement des opérations…"
            message="Récupération des rentrées et sorties."
          />
        ) : items.length === 0 ? (
          <ComptaState
            type="empty"
            icon="💵"
            title="Aucune opération espèces"
            message="Aucune opération ne correspond à ces filtres."
            onRetry={() => refetch()}
          />
        ) : (
          <div className="compta-op-list">
            {items.map((it) => {
              const modifiable = it.modifiable !== undefined
                ? it.modifiable
                : it.modifiable_encore_jours > 0
                  && it.statut !== 'ANNULEE'
                  && it.statut !== 'APPROUVEE';
              return (
                <article
                  key={it.id}
                  className={`compta-op-card${it.type === 'RENTREE' ? ' is-rentree' : ' is-sortie'}${it.statut === 'ANNULEE' ? ' is-cancelled' : ''}`}
                >
                  <div className="compta-op-main">
                    <div className="compta-op-pdv">
                      <span className="compta-op-pdvnum">{it.pdv_numero || '—'}</span>
                      <span className="compta-op-pdvnom">{it.pdv_nom || '—'}</span>
                    </div>
                    <div className="compta-op-amounts">
                      <span
                        className={`compta-badge ${
                          it.type === 'RENTREE' ? 'compta-badge-vert' : 'compta-badge-rouge'
                        }`}
                      >
                        {ESPECE_TYPE_LABELS[it.type] || it.type}
                      </span>
                      <strong className="compta-op-montant">
                        {fmtMontant(it.montant)}{' '}
                        <span className="compta-op-devise">FCFA</span>
                      </strong>
                    </div>
                  </div>
                  <div className="compta-op-meta">
                    <span className="compta-op-date">
                      <span aria-hidden="true">🗓️</span> {fmtDateJour(it.date)}
                    </span>
                    <span className="compta-chip compta-chip-mode">
                      <span aria-hidden="true">{ESPECE_MODE_ICONS[it.mode] || '💳'}</span>
                      {ESPECE_MODE_LABELS[it.mode] || it.mode}
                    </span>
                    {it.mode === 'BANQUE' && it.nom_banque ? (
                      <span className="compta-op-extra">{it.nom_banque}</span>
                    ) : null}
                    {it.mode === 'CHEQUE' && it.num_cheque ? (
                      <span className="compta-op-extra">N° {it.num_cheque}</span>
                    ) : null}
                    <span className="compta-op-extra">N° reçu : {it.num_recu || '—'}</span>
                    <span className="compta-op-extra">👤 {it.auteur_nom || '—'}</span>
                    <span className={`compta-badge ${statutBadgeClass(it.statut)}`}>
                      {ESPECE_STATUT_LABELS[it.statut] || it.statut}
                    </span>
                    <span
                      className={`compta-op-delai ${modifiable ? 'is-modifiable' : 'is-locked'}`}
                    >
                      {modifiable
                        ? `modifiable encore ${it.modifiable_encore_jours} j`
                        : 'Verrouillé'}
                    </span>
                  </div>
                  <div className="compta-op-actions">
                    {it.statut === 'BROUILLON' && (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => validerOperation(it)}
                      >
                        Valider
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn compta-btn-secondary btn-sm"
                      onClick={() => startEdit(it)}
                      disabled={!modifiable}
                      title={!modifiable ? 'Verrouillé' : undefined}
                    >
                      Modifier
                    </button>
                    <button
                      type="button"
                      className="btn compta-btn-danger btn-sm"
                      onClick={() => annulerOperation(it)}
                      disabled={!modifiable}
                      title={!modifiable ? 'Verrouillé' : undefined}
                    >
                      Annuler
                    </button>
                    <button
                      type="button"
                      className="btn compta-btn-secondary btn-sm"
                      onClick={() => setHisto(it)}
                    >
                      Historique
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}

        <div className="compta-pagination compta-pagination-modern">
          {isFetching && !isLoading && (
            <span className="compta-pagination-updating">Mise à jour…</span>
          )}
          <span className="compta-pagination-count">{count} opération(s)</span>
          <span className="compta-pagination-pages">
            Page {page + 1} / {totalPages}
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm compta-pagination-btn"
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            disabled={page <= 0}
          >
            ← Précédent
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm compta-pagination-btn"
            onClick={() => setPage((p) => p + 1)}
            disabled={page + 1 >= totalPages}
          >
            Suivant →
          </button>
        </div>
      </div>

      {histo && (
        <EspeceHistoriqueModal espece={histo} onClose={() => setHisto(null)} />
      )}
    </>
  );
}

function EspeceHistoriqueModal({ espece, onClose }) {
  const { data, isLoading, error } = useQuery(
    ['compta-espece-historique', espece.id],
    async () => {
      const { data: res } = await api.get(`/compta/especes/${espece.id}/historique`);
      return res;
    },
    { refetchOnWindowFocus: false },
  );

  const items = data?.items || [];

  return (
    <div className="compta-modal-overlay" onClick={onClose}>
      <div className="compta-modal" onClick={(e) => e.stopPropagation()}>
        <div className="compta-modal-head">
          <div>
            <h2>Historique — opération #{espece.id}</h2>
            <p>
              {fmtDateJour(espece.date)} · {espece.pdv_numero || '—'} — {espece.pdv_nom || '—'}
              {' · '}
              <Montant valeur={espece.montant} />
            </p>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            ✕ Fermer
          </button>
        </div>

        {error && (
          <ComptaState
            type="error"
            title="Impossible de charger l’historique"
            message={apiError(error)}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement de l’historique…"
            message="Récupération des entrées d’audit de l’opération."
          />
        ) : items.length === 0 ? (
          <ComptaState
            type="empty"
            icon="📜"
            title="Aucune entrée d’audit"
            message="Aucune action n’a été enregistrée pour cette opération."
          />
        ) : (
          <div className="compta-audit-list">
            {items.map((h) => (
              <div key={h.id} className="compta-audit-item">
                <div className="compta-audit-head">
                  <span
                    className={`compta-badge ${
                      h.action === 'CREATE'
                        ? 'compta-badge-vert'
                        : h.action === 'CANCEL'
                          ? 'compta-badge-rouge'
                          : h.action === 'VALIDATE'
                            ? 'compta-badge-orange'
                            : 'compta-badge-gris'
                    }`}
                  >
                    {ESPECE_AUDIT_LABELS[h.action] || h.action}
                  </span>
                  <span style={{ whiteSpace: 'nowrap' }}>{fmtDate(h.created_at)}</span>
                  <span>{h.auteur_nom || '—'}</span>
                </div>
                <div className="compta-audit-values">
                  {h.ancienne_valeur && (
                    <div>
                      <span className="label">Avant</span>
                      <pre>{JSON.stringify(h.ancienne_valeur, null, 2)}</pre>
                    </div>
                  )}
                  {h.nouvelle_valeur && (
                    <div>
                      <span className="label">Après</span>
                      <pre>{JSON.stringify(h.nouvelle_valeur, null, 2)}</pre>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Trésorerie / Caisse des gestionnaires (Lot 5)
// ─────────────────────────────────────────────────────────────────────────────

const CAISSE_TYPE_LABELS = {
  REMISE_SUPERVISEUR: 'Remise superviseur',
  TRANSFERT_GESTIONNAIRE: 'Transfert gestionnaire',
};
const CAISSE_TYPE_ICONS = {
  REMISE_SUPERVISEUR: '🤝',
  TRANSFERT_GESTIONNAIRE: '🔄',
};
const CAISSE_STATUT_LABELS = {
  BROUILLON: 'Brouillon',
  VALIDE: 'Validé',
  ANNULEE: 'Annulée',
};

function TresorerieTab() {
  const { user } = useAuthStore();
  const queryClient = useQueryClient();
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const estGestionnaire = role === 'gestionnaire';
  const estSuperviseur = role === 'superviseur';
  const estAdmin = role === 'admin';
  const accesComplet = FULL_ACCESS_ROLES.includes(role);
  const peutChoisirGestionnaire = accesComplet;
  const peutCreerSoldeInitial = estGestionnaire
    || ['admin', 'manager', 'rc'].includes(role);
  const peutCreerMouvement = estGestionnaire || estSuperviseur;
  const monNom = `${user?.prenom || ''} ${user?.nom || ''}`.trim()
    || user?.email
    || '';

  const [gestionnaireId, setGestionnaireId] = useState('');
  const [soldeForm, setSoldeForm] = useState({ date: todayISO(), montant: '' });
  const [soldeEditing, setSoldeEditing] = useState(false);
  const [soldeSaving, setSoldeSaving] = useState(false);
  const [soldeError, setSoldeError] = useState(null);
  const [soldeSuccess, setSoldeSuccess] = useState(null);
  const [form, setForm] = useState({
    type: estSuperviseur ? 'REMISE_SUPERVISEUR' : 'TRANSFERT_GESTIONNAIRE',
    destinataire_id: '',
    date: todayISO(),
    montant: '',
    num_recu: '',
    motif: '',
  });
  const [apercu, setApercu] = useState(null);
  const [editing, setEditing] = useState(null);
  const [editingMotif, setEditingMotif] = useState('');
  const [mvtError, setMvtError] = useState(null);
  const [mvtSuccess, setMvtSuccess] = useState(null);
  const [mvtSaving, setMvtSaving] = useState(false);
  const [filters, setFilters] = useState({
    type: '',
    statut: '',
    depuis: '',
    jusquA: '',
  });
  const [page, setPage] = useState(0);
  const limit = 50;

  const rafraichirCaisse = () => queryClient.invalidateQueries({
    predicate: (query) => {
      const key = Array.isArray(query.queryKey)
        ? query.queryKey[0]
        : query.queryKey;
      return typeof key === 'string' && key.startsWith('compta-caisse');
    },
  });

  const { data: gestionnairesData, isLoading: gestionnairesLoading } = useQuery(
    ['compta-caisse-gestionnaires'],
    async () => {
      const { data } = await api.get('/compta/caisse/gestionnaires');
      return data;
    },
    { refetchOnWindowFocus: false },
  );
  const gestionnaires = Array.isArray(gestionnairesData) ? gestionnairesData : [];

  useEffect(() => {
    if (!peutChoisirGestionnaire || gestionnaireId) return;
    if (gestionnaires.length > 0) setGestionnaireId(String(gestionnaires[0].id));
  }, [peutChoisirGestionnaire, gestionnaires, gestionnaireId]);

  const cibleParam = estGestionnaire
    ? String(user?.id ?? '')
    : (peutChoisirGestionnaire ? gestionnaireId : '');

  const {
    data: soldeInitialData,
    isLoading: soldeInitialLoading,
  } = useQuery(
    ['compta-caisse-solde-initial', cibleParam],
    async () => {
      const params = {};
      if (!estGestionnaire && cibleParam) params.gestionnaire = cibleParam;
      const { data } = await api.get('/compta/caisse/solde-initial', { params });
      return data;
    },
    {
      enabled: !estSuperviseur
        && (estGestionnaire || (peutChoisirGestionnaire && !!cibleParam)),
      refetchOnWindowFocus: false,
    },
  );

  useEffect(() => {
    if (!soldeInitialData) {
      setSoldeForm({ date: todayISO(), montant: '' });
      setSoldeEditing(false);
      return;
    }
    setSoldeForm({
      date: soldeInitialData.date_reference
        ? String(soldeInitialData.date_reference).slice(0, 10)
        : todayISO(),
      montant: soldeInitialData.montant !== null
        && soldeInitialData.montant !== undefined
        ? String(soldeInitialData.montant)
        : '',
    });
    setSoldeEditing(false);
  }, [
    soldeInitialData?.id,
    soldeInitialData?.existe,
    soldeInitialData?.date_reference,
    soldeInitialData?.montant,
    cibleParam,
  ]);

  const { data: soldesData, isLoading: soldesLoading } = useQuery(
    ['compta-caisse-soldes', cibleParam],
    async () => {
      const params = {};
      if (!estGestionnaire && cibleParam) params.gestionnaire = cibleParam;
      const { data } = await api.get('/compta/caisse/soldes', { params });
      return data;
    },
    {
      enabled: !estSuperviseur && (estGestionnaire || peutChoisirGestionnaire),
      refetchOnWindowFocus: false,
    },
  );

  useEffect(() => {
    setPage(0);
  }, [filters.type, filters.statut, filters.depuis, filters.jusquA, gestionnaireId]);

  const {
    data: mouvementsData,
    isLoading,
    isFetching,
    error: mouvementsError,
    refetch,
  } = useQuery(
    ['compta-caisse-mouvements', cibleParam, filters, page],
    async () => {
      const params = { skip: page * limit, limit };
      if (!estGestionnaire && cibleParam) params.gestionnaire = cibleParam;
      if (filters.type) params.type = filters.type;
      if (filters.statut) params.statut = filters.statut;
      if (filters.depuis) params.depuis = filters.depuis;
      if (filters.jusquA) params.jusqu_a = filters.jusquA;
      const { data } = await api.get('/compta/caisse/mouvements', { params });
      return data;
    },
    { keepPreviousData: true, refetchOnWindowFocus: false },
  );

  const soldes = soldesData?.items || [];
  const soldeItem = estGestionnaire
    ? soldes[0]
    : (soldes.find((s) => String(s.gestionnaire_id) === String(cibleParam)) || soldes[0]);
  const mouvements = mouvementsData?.items || [];
  const count = mouvementsData?.count || 0;
  const totalPages = Math.max(1, Math.ceil(count / limit));
  const peutSaisirSoldeCible = peutCreerSoldeInitial && (estGestionnaire || !!cibleParam);

  const typesAutorises = estSuperviseur
    ? ['REMISE_SUPERVISEUR']
    : estGestionnaire
      ? ['TRANSFERT_GESTIONNAIRE']
      : (editing ? [editing.type] : []);
  const typeDefaut = estSuperviseur ? 'REMISE_SUPERVISEUR' : 'TRANSFERT_GESTIONNAIRE';

  useEffect(() => {
    if (estSuperviseur) {
      setForm((prev) => ({ ...prev, type: 'REMISE_SUPERVISEUR' }));
    } else if (estGestionnaire) {
      setForm((prev) => ({ ...prev, type: 'TRANSFERT_GESTIONNAIRE' }));
    }
  }, [estSuperviseur, estGestionnaire]);

  const destinatairesDispos = useMemo(() => {
    if (!estGestionnaire) return gestionnaires;
    return gestionnaires.filter((g) => String(g.id) !== String(user?.id));
  }, [gestionnaires, estGestionnaire, user?.id]);
  const optionsDestinataires = [...destinatairesDispos];
  if (
    editing
    && editing.destinataire_id
    && !optionsDestinataires.some(
      (g) => String(g.id) === String(editing.destinataire_id),
    )
  ) {
    optionsDestinataires.push({
      id: editing.destinataire_id,
      nom_complet: editing.destinataire_nom
        || `Gestionnaire #${editing.destinataire_id}`,
    });
  }

  const setFormField = (key, value) => setForm((prev) => ({ ...prev, [key]: value }));
  const setFilter = (key, value) => setFilters((prev) => ({ ...prev, [key]: value }));

  const enregistrerSoldeInitial = async () => {
    setSoldeError(null);
    setSoldeSuccess(null);
    if (!estGestionnaire && !cibleParam) {
      setSoldeError('Sélectionnez un gestionnaire.');
      return;
    }
    if (!soldeForm.date) {
      setSoldeError('La date de référence est obligatoire.');
      return;
    }
    const montantNum = Number(soldeForm.montant);
    if (
      soldeForm.montant === ''
      || !Number.isFinite(montantNum)
      || !Number.isInteger(montantNum)
      || montantNum < 0
    ) {
      setSoldeError('Le solde initial doit être un entier FCFA supérieur ou égal à 0.');
      return;
    }
    const payload = {
      date_reference: soldeForm.date,
      montant: montantNum,
    };
    if (!estGestionnaire) payload.gestionnaire_id = Number(cibleParam);
    setSoldeSaving(true);
    try {
      const etaitExistant = !!soldeInitialData?.existe;
      await api.post('/compta/caisse/solde-initial', payload);
      setSoldeSuccess(
        etaitExistant ? 'Solde initial modifié.' : 'Solde initial enregistré.',
      );
      setSoldeEditing(false);
      await rafraichirCaisse();
    } catch (e) {
      setSoldeError(apiError(e));
    } finally {
      setSoldeSaving(false);
    }
  };

  const annulerEditionSolde = () => {
    setSoldeEditing(false);
    if (soldeInitialData?.existe) {
      setSoldeForm({
        date: soldeInitialData.date_reference
          ? String(soldeInitialData.date_reference).slice(0, 10)
          : todayISO(),
        montant: soldeInitialData.montant !== null
          && soldeInitialData.montant !== undefined
          ? String(soldeInitialData.montant)
          : '',
      });
    }
  };

  const buildMouvementPayload = () => {
    if (!typesAutorises.includes(form.type)) {
      return { error: 'Type de mouvement non autorisé pour votre rôle.' };
    }
    if (!form.destinataire_id) {
      return { error: 'Sélectionnez le gestionnaire bénéficiaire.' };
    }
    if (estGestionnaire && String(form.destinataire_id) === String(user?.id)) {
      return { error: 'Transfert vers soi-même interdit.' };
    }
    if (!form.date) return { error: 'La date est obligatoire.' };
    const montantNum = Number(form.montant);
    if (
      form.montant === ''
      || !Number.isFinite(montantNum)
      || !Number.isInteger(montantNum)
      || montantNum <= 0
    ) {
      return { error: 'Le montant doit être un entier FCFA supérieur à 0.' };
    }
    return {
      payload: {
        type: form.type,
        destinataire_id: Number(form.destinataire_id),
        date: form.date,
        montant: montantNum,
        num_recu: form.num_recu.trim() || null,
        motif: form.motif.trim() || null,
      },
    };
  };

  const resetMouvementForm = () => {
    setEditing(null);
    setEditingMotif('');
    setApercu(null);
    setForm({
      type: typeDefaut,
      destinataire_id: '',
      date: todayISO(),
      montant: '',
      num_recu: '',
      motif: '',
    });
  };

  const handleApercu = () => {
    const res = buildMouvementPayload();
    if (res.error) {
      setMvtError(res.error);
      setMvtSuccess(null);
      return;
    }
    setMvtError(null);
    setMvtSuccess(null);
    setApercu({ payload: res.payload, editingId: editing ? editing.id : null });
  };

  const handleConfirm = async () => {
    if (!apercu) return;
    setMvtSaving(true);
    setMvtError(null);
    setMvtSuccess(null);
    try {
      if (apercu.editingId) {
        const config = editingMotif ? { params: { motif: editingMotif } } : undefined;
        await api.patch(
          `/compta/caisse/mouvements/${apercu.editingId}`,
          apercu.payload,
          config,
        );
        setMvtSuccess('Mouvement modifié.');
      } else {
        const { data: created } = await api.post('/compta/caisse/mouvements', apercu.payload);
        try {
          await api.post(`/compta/caisse/mouvements/${created.id}/valider`);
          setMvtSuccess('Mouvement enregistré et validé.');
        } catch (valErr) {
          setMvtError(
            `Mouvement enregistré en brouillon, mais validation impossible : ${apiError(valErr)}`,
          );
        }
      }
      resetMouvementForm();
      await rafraichirCaisse();
    } catch (e) {
      setMvtError(apiError(e));
    } finally {
      setMvtSaving(false);
    }
  };

  const startEdit = (it, overrideMotif = '') => {
    setEditing(it);
    setEditingMotif(overrideMotif || '');
    setApercu(null);
    setMvtError(null);
    setMvtSuccess(null);
    setForm({
      type: it.type,
      destinataire_id: it.destinataire_id ? String(it.destinataire_id) : '',
      date: it.date ? String(it.date).slice(0, 10) : todayISO(),
      montant: it.montant !== null && it.montant !== undefined
        ? String(it.montant)
        : '',
      num_recu: it.num_recu || '',
      motif: it.motif || '',
    });
    if (typeof window !== 'undefined' && window.scrollTo) {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  };

  const demanderMotifOverride = (it, actionLabel) => {
    const delaiDepasse = !it.modifiable && it.statut !== 'ANNULEE';
    if (!delaiDepasse && it.statut !== 'VALIDE') return '';
    const motif = window.prompt(
      `Motif administrateur pour ${actionLabel} ce mouvement :`,
    );
    if (motif === null) return null;
    if (!motif.trim()) {
      window.alert('Le motif administrateur est obligatoire.');
      return null;
    }
    return motif.trim();
  };

  const handleModifierClick = (it) => {
    if (!(String(it.auteur_id) === String(user?.id) || accesComplet)) return;
    if (it.statut === 'ANNULEE') return;
    if (!it.modifiable && !estAdmin) return;
    let override = '';
    if (estAdmin) {
      const motif = demanderMotifOverride(it, 'modifier');
      if (motif === null) return;
      override = motif;
    }
    startEdit(it, override);
  };

  const annulerOperation = async (it) => {
    if (!(String(it.auteur_id) === String(user?.id) || accesComplet)) return;
    if (it.statut === 'ANNULEE') return;
    if (!it.modifiable && !estAdmin) return;
    let override = '';
    if (estAdmin) {
      const motif = demanderMotifOverride(it, 'annuler');
      if (motif === null) return;
      override = motif;
    }
    const ok = window.confirm(
      `Annuler le mouvement du ${fmtDateJour(it.date)} (${fmtMontant(it.montant)} FCFA) ?`,
    );
    if (!ok) return;
    setMvtError(null);
    setMvtSuccess(null);
    try {
      await api.delete(
        `/compta/caisse/mouvements/${it.id}`,
        override ? { params: { motif: override } } : undefined,
      );
      setMvtSuccess('Mouvement annulé.');
      if (editing && editing.id === it.id) resetMouvementForm();
      await rafraichirCaisse();
    } catch (e) {
      setMvtError(apiError(e));
    }
  };

  const validerOperation = async (it) => {
    setMvtError(null);
    setMvtSuccess(null);
    try {
      await api.post(`/compta/caisse/mouvements/${it.id}/valider`);
      setMvtSuccess('Mouvement validé.');
      await rafraichirCaisse();
    } catch (e) {
      setMvtError(apiError(e));
    }
  };

  const soldeInitialForm = (
    <div className="compta-caisse-solde-form">
      <div className="compta-form-grid">
        <div className="field">
          <label htmlFor="compta-caisse-solde-date">Date de référence</label>
          <input
            id="compta-caisse-solde-date"
            type="date"
            value={soldeForm.date}
            onChange={(e) => setSoldeForm((prev) => ({ ...prev, date: e.target.value }))}
          />
        </div>
        <div className="field">
          <label htmlFor="compta-caisse-solde-montant">Montant (FCFA entier)</label>
          <input
            id="compta-caisse-solde-montant"
            type="number"
            min="0"
            step="1"
            inputMode="numeric"
            value={soldeForm.montant}
            onChange={(e) => setSoldeForm((prev) => ({ ...prev, montant: e.target.value }))}
            placeholder="Ex. 200000"
          />
        </div>
      </div>
      <div className="compta-actions">
        <button
          type="button"
          className="btn btn-primary"
          onClick={enregistrerSoldeInitial}
          disabled={soldeSaving}
        >
          {soldeSaving
            ? 'Enregistrement…'
            : soldeInitialData?.existe
              ? 'Enregistrer la modification'
              : 'Enregistrer le solde initial'}
        </button>
        {soldeEditing && (
          <button
            type="button"
            className="btn compta-btn-secondary"
            onClick={annulerEditionSolde}
            disabled={soldeSaving}
          >
            Annuler
          </button>
        )}
      </div>
    </div>
  );

  const emetteurApercu = apercu?.editingId && editing
    ? editing.emetteur_nom
    : monNom;
  const destinataireApercu = apercu
    ? (
      optionsDestinataires.find(
        (g) => String(g.id) === String(apercu.payload.destinataire_id),
      )?.nom_complet
      || (editing && String(editing.destinataire_id) === String(apercu.payload.destinataire_id)
        ? editing.destinataire_nom
        : `Gestionnaire #${apercu.payload.destinataire_id}`)
    )
    : '';

  return (
    <>
      <Legende
        onglet="tresorerie"
        titre="Comprendre la trésorerie / caisse des gestionnaires"
        texte="Chaque gestionnaire dispose d'une caisse en espèces. Le solde de caisse = solde initial + remises reçues + transferts reçus − transferts envoyés (seuls les mouvements VALIDE comptent). Les remises d'un superviseur et les transferts entre gestionnaires s'appliquent automatiquement dès validation, sans acceptation du destinataire."
        puces={[
          'Remise superviseur : un superviseur remet de l’argent à un gestionnaire (+ caisse du gestionnaire).',
          'Transfert gestionnaire : un gestionnaire envoie de l’argent à un autre gestionnaire (− caisse émetteur, + caisse destinataire).',
          'Aperçu obligatoire avant validation ; modification / annulation possibles pendant 7 jours (override admin tracé par un motif).',
        ]}
      />

      {peutChoisirGestionnaire && (
        <div className="compta-card compta-caisse-selector-card">
          <div className="compta-head-row">
            <div>
              <h2 className="compta-card-title">Caisse à consulter</h2>
              <p className="compta-hint compta-card-sub">
                Sélectionnez un gestionnaire pour voir sa caisse (KPI et mouvements).
              </p>
            </div>
          </div>
          <div className="compta-field compta-caisse-selector-field">
            <label htmlFor="compta-caisse-gestionnaire">Gestionnaire</label>
            <div className="compta-select-wrap">
              <select
                id="compta-caisse-gestionnaire"
                className="compta-select"
                value={gestionnaireId}
                onChange={(e) => setGestionnaireId(e.target.value)}
                disabled={gestionnairesLoading}
              >
                <option value="">
                  {gestionnairesLoading
                    ? 'Chargement des gestionnaires…'
                    : '— Choisir un gestionnaire —'}
                </option>
                {gestionnaires.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.nom_complet || g.email}
                  </option>
                ))}
              </select>
              <span className="compta-select-chevron" aria-hidden="true" />
            </div>
            {!gestionnairesLoading && gestionnaires.length === 0 && (
              <span className="compta-hint">Aucun gestionnaire actif disponible.</span>
            )}
          </div>
        </div>
      )}

      {!estSuperviseur && (
        <>
          <div className="compta-card compta-caisse-solde-card">
            <div className="compta-head-row">
              <div>
                <h2 className="compta-card-title">Solde initial de la caisse</h2>
                <p className="compta-hint compta-card-sub">
                  Saisi une seule fois au démarrage avec une date précise. Modifiable
                  uniquement par l’administrateur (action tracée).
                </p>
              </div>
              {soldeInitialData?.existe && estAdmin && !soldeEditing && (
                <button
                  type="button"
                  className="btn compta-btn-secondary btn-sm"
                  onClick={() => setSoldeEditing(true)}
                >
                  Modifier
                </button>
              )}
            </div>
            {soldeError && (
              <div className="compta-error">
                <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
                <span>{soldeError}</span>
              </div>
            )}
            {soldeSuccess && (
              <div className="compta-success">
                <span className="compta-alert-icon" aria-hidden="true">✅</span>
                <span>{soldeSuccess}</span>
              </div>
            )}
            {soldeInitialLoading ? (
              <ComptaState
                type="loading"
                title="Chargement du solde initial…"
                message="Récupération du solde initial de la caisse."
              />
            ) : soldeInitialData?.existe ? (
              soldeEditing ? soldeInitialForm : (
                <div className="compta-caisse-solde-display">
                  <div className="compta-caisse-solde-meta">
                    <span className="compta-caisse-label">Date de référence</span>
                    <strong>{fmtDateJour(soldeInitialData.date_reference)}</strong>
                  </div>
                  <div className="compta-caisse-solde-montant">
                    <span className="compta-caisse-label">Montant</span>
                    <Montant valeur={soldeInitialData.montant} />
                  </div>
                </div>
              )
            ) : peutSaisirSoldeCible ? (
              soldeInitialForm
            ) : (
              <p className="compta-hint">
                {cibleParam
                  ? 'Aucun solde initial enregistré pour ce gestionnaire.'
                  : 'Sélectionnez un gestionnaire pour consulter ou saisir son solde initial.'}
              </p>
            )}
          </div>

          <div className="compta-grid compta-kpi-grid compta-caisse-kpi-grid">
            <div className="compta-caisse-kpi-solde">
              <Stat
                label="Solde de caisse"
                value={<Montant valeur={soldeItem?.solde_caisse ?? 0} />}
                tone={(soldeItem?.solde_caisse ?? 0) < 0 ? 'rouge' : 'orange'}
                sub={soldeItem?.gestionnaire_nom || '—'}
                icon="🏦"
              />
            </div>
            <Stat
              label="Solde initial"
              value={<Montant valeur={soldeItem?.solde_initial ?? 0} />}
              sub={soldeItem?.date_reference
                ? `au ${fmtDateJour(soldeItem.date_reference)}`
                : 'non saisi'}
              icon="🧾"
            />
            <Stat
              label="Remises reçues"
              value={<Montant valeur={soldeItem?.total_remises ?? 0} />}
              tone="vert"
              icon="🤝"
            />
            <Stat
              label="Transferts reçus"
              value={<Montant valeur={soldeItem?.total_transferts_recus ?? 0} />}
              tone="vert"
              icon="📥"
            />
            <Stat
              label="Transferts envoyés"
              value={<Montant valeur={soldeItem?.total_transferts_envoyes ?? 0} />}
              tone="rouge"
              icon="📤"
            />
          </div>
          {soldesLoading && (
            <div className="compta-hint" style={{ marginTop: -6, marginBottom: 12 }}>
              Mise à jour des soldes…
            </div>
          )}
        </>
      )}

      {estSuperviseur && (
        <p className="compta-hint">
          Vous voyez uniquement vos propres remises aux gestionnaires.
        </p>
      )}

      {(peutCreerMouvement || editing) && (
        <div className="compta-card compta-espece-form-card compta-caisse-form-card">
          <div className="compta-head-row">
            <div>
              <h2 className="compta-card-title">
                {editing
                  ? `Modifier le mouvement #${editing.id}`
                  : 'Nouveau mouvement de caisse'}
              </h2>
              <p className="compta-hint compta-card-sub">
                {estSuperviseur
                  ? 'Remise d’un superviseur à un gestionnaire. Application automatique dès validation.'
                  : estGestionnaire
                    ? 'Transfert d’un gestionnaire à un autre. Application automatique dès validation.'
                    : 'Modification d’un mouvement existant (override administrateur tracé).'}
              </p>
            </div>
            {editing && (
              <button
                type="button"
                className="btn compta-btn-secondary btn-sm"
                onClick={() => resetMouvementForm()}
              >
                Annuler la modification
              </button>
            )}
          </div>

          {mvtError && (
            <div className="compta-error">
              <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
              <span>{mvtError}</span>
            </div>
          )}
          {mvtSuccess && (
            <div className="compta-success">
              <span className="compta-alert-icon" aria-hidden="true">✅</span>
              <span>{mvtSuccess}</span>
            </div>
          )}

          {apercu ? (
            <div className="compta-receipt">
              <div className="compta-receipt-head">
                <div>
                  <span className="compta-receipt-eyebrow">Aperçu du mouvement</span>
                  <h3 className="compta-receipt-title">
                    {apercu.editingId
                      ? `Modification du mouvement #${apercu.editingId}`
                      : 'Nouveau mouvement de caisse'}
                  </h3>
                </div>
                <span
                  className={`compta-receipt-type ${
                    apercu.payload.type === 'REMISE_SUPERVISEUR'
                      ? 'is-remise'
                      : 'is-transfert'
                  }`}
                >
                  {CAISSE_TYPE_LABELS[apercu.payload.type] || apercu.payload.type}
                </span>
              </div>
              <div className="compta-receipt-amount">
                <Montant valeur={apercu.payload.montant} />
              </div>
              <dl className="compta-receipt-rows">
                <div className="compta-receipt-row">
                  <dt>Émetteur</dt>
                  <dd>{emetteurApercu || '—'}</dd>
                </div>
                <div className="compta-receipt-row">
                  <dt>Bénéficiaire</dt>
                  <dd>{destinataireApercu || '—'}</dd>
                </div>
                <div className="compta-receipt-row">
                  <dt>Date</dt>
                  <dd>{fmtDateJour(apercu.payload.date)}</dd>
                </div>
                <div className="compta-receipt-row">
                  <dt>N° de reçu</dt>
                  <dd>{apercu.payload.num_recu || '—'}</dd>
                </div>
                <div className="compta-receipt-row">
                  <dt>Motif</dt>
                  <dd>{apercu.payload.motif || '—'}</dd>
                </div>
              </dl>
              <div className="compta-receipt-actions">
                <button
                  type="button"
                  className="btn btn-primary compta-btn-confirm"
                  onClick={handleConfirm}
                  disabled={mvtSaving}
                >
                  {mvtSaving
                    ? 'Enregistrement…'
                    : apercu.editingId
                      ? 'Confirmer la modification'
                      : 'Confirmer et valider'}
                </button>
                <button
                  type="button"
                  className="btn compta-btn-secondary"
                  onClick={() => setApercu(null)}
                  disabled={mvtSaving}
                >
                  Modifier
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="compta-espece-form-grid">
                <div className="compta-field compta-span-2">
                  <label>Type de mouvement</label>
                  <div
                    className="compta-segmented compta-segmented-type"
                    role="group"
                    aria-label="Type de mouvement de caisse"
                  >
                    {['REMISE_SUPERVISEUR', 'TRANSFERT_GESTIONNAIRE'].map((t) => {
                      const autorise = typesAutorises.includes(t);
                      const active = form.type === t;
                      return (
                        <button
                          key={t}
                          type="button"
                          disabled={!autorise}
                          className={`compta-seg-btn ${
                            t === 'REMISE_SUPERVISEUR'
                              ? 'compta-caisse-seg-remise'
                              : 'compta-caisse-seg-transfert'
                          }${active ? ' is-active' : ''}`}
                          aria-pressed={active}
                          onClick={() => autorise && setFormField('type', t)}
                          title={!autorise ? 'Non autorisé pour votre rôle' : undefined}
                        >
                          <span className="compta-seg-icon" aria-hidden="true">
                            {CAISSE_TYPE_ICONS[t]}
                          </span>
                          <span className="compta-seg-label">{CAISSE_TYPE_LABELS[t]}</span>
                          <span className="compta-seg-sub">
                            {t === 'REMISE_SUPERVISEUR'
                              ? 'Superviseur → gestionnaire'
                              : 'Gestionnaire → gestionnaire'}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="compta-field compta-span-2">
                  <label htmlFor="compta-caisse-destinataire">
                    Bénéficiaire (gestionnaire)
                  </label>
                  <div className="compta-select-wrap">
                    <select
                      id="compta-caisse-destinataire"
                      className="compta-select"
                      value={form.destinataire_id}
                      onChange={(e) => setFormField('destinataire_id', e.target.value)}
                    >
                      <option value="">— Choisir un gestionnaire —</option>
                      {optionsDestinataires.map((g) => (
                        <option key={g.id} value={g.id}>
                          {g.nom_complet || g.email}
                        </option>
                      ))}
                    </select>
                    <span className="compta-select-chevron" aria-hidden="true" />
                  </div>
                  {estGestionnaire
                    && !gestionnairesLoading
                    && destinatairesDispos.length === 0 && (
                      <span className="compta-field-note">
                        Aucun autre gestionnaire actif n’est disponible.
                      </span>
                    )}
                </div>

                <div className="compta-field">
                  <label htmlFor="compta-caisse-date">Date</label>
                  <input
                    id="compta-caisse-date"
                    type="date"
                    className="compta-input compta-input-date"
                    value={form.date}
                    onChange={(e) => setFormField('date', e.target.value)}
                  />
                </div>

                <div className="compta-field">
                  <label htmlFor="compta-caisse-montant">Montant (FCFA entier)</label>
                  <div className="compta-amount-wrap">
                    <input
                      id="compta-caisse-montant"
                      type="number"
                      min="1"
                      step="1"
                      inputMode="numeric"
                      className="compta-input compta-input-amount"
                      value={form.montant}
                      onChange={(e) => setFormField('montant', e.target.value)}
                      placeholder="Ex. 150000"
                    />
                    <span className="compta-amount-suffix" aria-hidden="true">FCFA</span>
                  </div>
                </div>

                <div className="compta-field">
                  <label htmlFor="compta-caisse-recu">N° de reçu (optionnel)</label>
                  <input
                    id="compta-caisse-recu"
                    type="text"
                    className="compta-input"
                    value={form.num_recu}
                    onChange={(e) => setFormField('num_recu', e.target.value)}
                    placeholder="Ex. REC-2025-001"
                  />
                </div>

                <div className="compta-field">
                  <label htmlFor="compta-caisse-motif">Motif (optionnel)</label>
                  <input
                    id="compta-caisse-motif"
                    type="text"
                    className="compta-input"
                    value={form.motif}
                    onChange={(e) => setFormField('motif', e.target.value)}
                    placeholder="Ex. Remise de fin de semaine"
                  />
                </div>
              </div>

              <div className="compta-actions compta-espece-actions">
                <button
                  type="button"
                  className="btn btn-primary compta-btn-confirm"
                  onClick={handleApercu}
                >
                  Aperçu
                </button>
              </div>
            </>
          )}
        </div>
      )}

      <div className="compta-card compta-espece-list-card">
        <div className="compta-head-row">
          <div>
            <h2 className="compta-card-title">Mouvements de caisse</h2>
            <p className="compta-hint compta-card-sub">
              {estSuperviseur
                ? 'Vos remises aux gestionnaires, triées par date décroissante.'
                : 'Triés par date décroissante. Le solde ne compte que les mouvements validés.'}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            {isFetching ? 'Actualisation…' : '🔄 Actualiser'}
          </button>
        </div>

        {mvtError && !(peutCreerMouvement || editing) && (
          <div className="compta-error">
            <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
            <span>{mvtError}</span>
          </div>
        )}
        {mvtSuccess && !(peutCreerMouvement || editing) && (
          <div className="compta-success">
            <span className="compta-alert-icon" aria-hidden="true">✅</span>
            <span>{mvtSuccess}</span>
          </div>
        )}

        {!estSuperviseur && (
          <div className="compta-totaux compta-caisse-totaux">
            <div className="compta-total compta-total-rentree">
              <span className="compta-total-label">Remises reçues</span>
              <span className="compta-total-value">
                <Montant valeur={soldeItem?.total_remises ?? 0} />
              </span>
            </div>
            <div className="compta-total compta-total-rentree">
              <span className="compta-total-label">Transferts reçus</span>
              <span className="compta-total-value">
                <Montant valeur={soldeItem?.total_transferts_recus ?? 0} />
              </span>
            </div>
            <div className="compta-total compta-total-sortie">
              <span className="compta-total-label">Transferts envoyés</span>
              <span className="compta-total-value">
                <Montant valeur={soldeItem?.total_transferts_envoyes ?? 0} />
              </span>
            </div>
          </div>
        )}

        <div className="compta-filter-bar compta-espece-filter-bar">
          {!estSuperviseur && (
            <div className="compta-field compta-field-sm">
              <label htmlFor="compta-caisse-filter-type">Type</label>
              <div className="compta-select-wrap">
                <select
                  id="compta-caisse-filter-type"
                  className="compta-select"
                  value={filters.type}
                  onChange={(e) => setFilter('type', e.target.value)}
                >
                  <option value="">Tous</option>
                  <option value="REMISE_SUPERVISEUR">Remises superviseur</option>
                  <option value="TRANSFERT_GESTIONNAIRE">Transferts gestionnaire</option>
                </select>
                <span className="compta-select-chevron" aria-hidden="true" />
              </div>
            </div>
          )}
          <div className="compta-field compta-field-sm">
            <label htmlFor="compta-caisse-filter-statut">Statut</label>
            <div className="compta-select-wrap">
              <select
                id="compta-caisse-filter-statut"
                className="compta-select"
                value={filters.statut}
                onChange={(e) => setFilter('statut', e.target.value)}
              >
                <option value="">Tous</option>
                <option value="BROUILLON">Brouillon</option>
                <option value="VALIDE">Validé</option>
                <option value="ANNULEE">Annulée</option>
              </select>
              <span className="compta-select-chevron" aria-hidden="true" />
            </div>
          </div>
          <div className="compta-field compta-field-date">
            <label htmlFor="compta-caisse-filter-depuis">Depuis</label>
            <input
              id="compta-caisse-filter-depuis"
              type="date"
              className="compta-input compta-input-date"
              value={filters.depuis}
              onChange={(e) => setFilter('depuis', e.target.value)}
            />
          </div>
          <div className="compta-field compta-field-date">
            <label htmlFor="compta-caisse-filter-jusqua">Jusqu’à</label>
            <input
              id="compta-caisse-filter-jusqua"
              type="date"
              className="compta-input compta-input-date"
              value={filters.jusquA}
              onChange={(e) => setFilter('jusquA', e.target.value)}
            />
          </div>
        </div>

        {mouvementsError && (
          <ComptaState
            type="error"
            title="Impossible de charger les mouvements de caisse"
            message={apiError(mouvementsError)}
            onRetry={() => refetch()}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement des mouvements…"
            message="Récupération des mouvements de caisse."
          />
        ) : mouvements.length === 0 ? (
          <ComptaState
            type="empty"
            icon="🏦"
            title="Aucun mouvement de caisse"
            message="Aucun mouvement ne correspond à ces filtres."
            onRetry={() => refetch()}
          />
        ) : (
          <div className="compta-op-list">
            {mouvements.map((it) => {
              const peutAgir = String(it.auteur_id) === String(user?.id)
                || accesComplet;
              const actionPossible = peutAgir
                && it.statut !== 'ANNULEE'
                && (it.modifiable || estAdmin);
              const delaiTexte = it.statut === 'ANNULEE'
                ? 'Annulé'
                : it.modifiable_encore_jours > 0
                  ? `modifiable encore ${it.modifiable_encore_jours} j`
                  : 'Verrouillé';
              return (
                <article
                  key={it.id}
                  className={`compta-op-card compta-caisse-op-card${
                    it.statut === 'ANNULEE' ? ' is-cancelled' : ''
                  }`}
                >
                  <div className="compta-op-main">
                    <div className="compta-op-pdv">
                      <span
                        className={`compta-badge ${
                          it.type === 'REMISE_SUPERVISEUR'
                            ? 'compta-badge-vert'
                            : 'compta-badge-orange'
                        }`}
                      >
                        <span aria-hidden="true">
                          {CAISSE_TYPE_ICONS[it.type] || '💸'}
                        </span>{' '}
                        {CAISSE_TYPE_LABELS[it.type] || it.type}
                      </span>
                      <span className="compta-op-pdvnom">
                        {it.emetteur_nom || '—'} → {it.destinataire_nom || '—'}
                      </span>
                    </div>
                    <div className="compta-op-amounts">
                      <strong className="compta-op-montant">
                        {fmtMontant(it.montant)}{' '}
                        <span className="compta-op-devise">FCFA</span>
                      </strong>
                    </div>
                  </div>
                  <div className="compta-op-meta">
                    <span className="compta-op-date">
                      <span aria-hidden="true">🗓️</span> {fmtDateJour(it.date)}
                    </span>
                    <span className="compta-op-extra">
                      N° reçu : {it.num_recu || '—'}
                    </span>
                    {it.motif ? (
                      <span className="compta-op-extra compta-caisse-motif">
                        Motif : {it.motif}
                      </span>
                    ) : null}
                    <span className={`compta-badge ${statutBadgeClass(it.statut)}`}>
                      {CAISSE_STATUT_LABELS[it.statut] || it.statut}
                    </span>
                    <span
                      className={`compta-op-delai ${
                        it.modifiable ? 'is-modifiable' : 'is-locked'
                      }`}
                    >
                      {delaiTexte}
                    </span>
                    {it.auteur_nom && (
                      <span className="compta-op-extra">👤 {it.auteur_nom}</span>
                    )}
                  </div>
                  <div className="compta-op-actions">
                    {it.statut === 'BROUILLON' && peutAgir && (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => validerOperation(it)}
                      >
                        Valider
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn compta-btn-secondary btn-sm"
                      onClick={() => handleModifierClick(it)}
                      disabled={!actionPossible}
                      title={!actionPossible ? 'Verrouillé' : undefined}
                    >
                      Modifier
                    </button>
                    <button
                      type="button"
                      className="btn compta-btn-danger btn-sm"
                      onClick={() => annulerOperation(it)}
                      disabled={!actionPossible}
                      title={!actionPossible ? 'Verrouillé' : undefined}
                    >
                      Annuler
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}

        <div className="compta-pagination compta-pagination-modern">
          {isFetching && !isLoading && (
            <span className="compta-pagination-updating">Mise à jour…</span>
          )}
          <span className="compta-pagination-count">{count} mouvement(s)</span>
          <span className="compta-pagination-pages">
            Page {page + 1} / {totalPages}
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm compta-pagination-btn"
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            disabled={page <= 0}
          >
            ← Précédent
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm compta-pagination-btn"
            onClick={() => setPage((p) => p + 1)}
            disabled={page + 1 >= totalPages}
          >
            Suivant →
          </button>
        </div>
      </div>
    </>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Validation (Lot 3) — journées superviseurs
// ─────────────────────────────────────────────────────────────────────────────

// Regroupe les opérations espèces VALIDE d'une journée par PDV, avec les
// sous-totaux (rentrées, sorties, solde) de chaque point de vente.
const groupEspecesParPdv = (especes) => {
  const groups = [];
  const index = new Map();
  (especes || []).forEach((op) => {
    const hasId = op.pdv_id !== null && op.pdv_id !== undefined;
    const key = hasId
      ? `id:${op.pdv_id}`
      : `nom:${op.pdv_numero || ''}|${op.pdv_nom || ''}`;
    if (!index.has(key)) {
      const group = {
        key,
        pdv_id: op.pdv_id,
        pdv_numero: op.pdv_numero,
        pdv_nom: op.pdv_nom,
        ops: [],
        rentrees: 0,
        sorties: 0,
        solde: 0,
      };
      index.set(key, group);
      groups.push(group);
    }
    const group = index.get(key);
    group.ops.push(op);
    const montant = Number(op.montant || 0);
    if (op.type === 'RENTREE') group.rentrees += montant;
    else if (op.type === 'SORTIE') group.sorties += montant;
  });
  groups.forEach((group) => {
    group.solde = group.rentrees - group.sorties;
  });
  groups.sort((a, b) => String(a.pdv_numero || '').localeCompare(
    String(b.pdv_numero || ''), 'fr', { numeric: true },
  ));
  return groups;
};

function ValidationTab() {
  const [dateJour, setDateJour] = useState(todayISO());
  const [statutFilter, setStatutFilter] = useState('');
  const [selected, setSelected] = useState(null);
  const { user } = useAuthStore();
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const isAdmin = role === 'admin';

  useEffect(() => {
    setSelected(null);
  }, [dateJour]);

  const {
    data: listData, isLoading, isFetching, error: listError, refetch,
  } = useQuery(
    ['compta-journees', dateJour, statutFilter],
    async () => {
      const params = { date: dateJour };
      if (statutFilter) params.statut = statutFilter;
      const { data } = await api.get('/compta/journees', { params });
      return data;
    },
    { keepPreviousData: true, refetchOnWindowFocus: false },
  );

  const items = listData?.items || [];

  return (
    <div className="compta-validation-layout">
      <Legende
        onglet="validation"
        titre="Comprendre la validation"
        texte="Le gestionnaire contrôle la journée d'un superviseur : il compare le solde espèces calculé par le logiciel au solde déclaré par le superviseur. Écart 0 → Approuver ; écart non nul → Approuver avec écart ou Rejeter, avec un motif. Une journée approuvée est verrouillée."
      />
      <div className="compta-card">
        <div className="compta-head-row">
          <div>
            <h2 style={{ margin: 0 }}>Validation des journées superviseurs</h2>
            <p className="compta-hint" style={{ margin: '4px 0 0' }}>
              Solde logiciel = rentrées VALIDE − sorties VALIDE. Écart = solde logiciel − solde déclaré.
            </p>
          </div>
        </div>

        <div className="compta-filters">
          <div className="field">
            <label>Date</label>
            <input
              type="date"
              value={dateJour}
              onChange={(e) => setDateJour(e.target.value)}
            />
          </div>
          <div className="field" style={{ minWidth: 180 }}>
            <label>Statut</label>
            <select
              value={statutFilter}
              onChange={(e) => setStatutFilter(e.target.value)}
            >
              <option value="">Toutes</option>
              <option value="EN_ATTENTE">En attente</option>
              <option value="APPROUVEES">Approuvées</option>
              <option value="REJETEES">Rejetées</option>
            </select>
          </div>
        </div>

        {listError && (
          <ComptaState
            type="error"
            title="Impossible de charger les journées"
            message={apiError(listError)}
            onRetry={() => refetch()}
          />
        )}

        {isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement des journées…"
            message="Récupération des journées superviseurs."
          />
        ) : items.length === 0 ? (
          <ComptaState
            type="empty"
            icon="✅"
            title="Aucun superviseur"
            message="Aucune journée ne correspond à ces filtres."
            onRetry={() => refetch()}
          />
        ) : (
          <div className="compta-journees-list">
            {items.map((it) => {
              const ecart = it.ecart;
              const ecartZero = ecart !== null && ecart !== undefined
                && Number(ecart) === 0;
              const selectedHere = selected
                && selected.superviseur_id === it.superviseur_id;
              const key = `${it.superviseur_id ?? it.superviseur_nom}-${it.date}`;
              return (
                <button
                  key={key}
                  type="button"
                  className={`compta-journee-card${selectedHere ? ' selected' : ''}`}
                  disabled={it.superviseur_id === null || it.superviseur_id === undefined}
                  title={
                    it.superviseur_id === null || it.superviseur_id === undefined
                      ? 'Détail indisponible : superviseur sans compte utilisateur'
                      : 'Voir les PDV et le détail de la journée'
                  }
                  onClick={() => {
                    if (it.superviseur_id === null || it.superviseur_id === undefined) {
                      return;
                    }
                    setSelected({
                      superviseur_id: it.superviseur_id,
                      superviseur_nom: it.superviseur_nom,
                      date: it.date,
                    });
                  }}
                >
                  <div className="compta-journee-head">
                    <span className="nom">{it.superviseur_nom || 'Superviseur inconnu'}</span>
                    <span
                      className={`compta-badge ${
                        JOURNEE_STATUT_CLASSES[it.statut] || 'compta-badge-gris'
                      }`}
                    >
                      {JOURNEE_STATUT_LABELS[it.statut] || it.statut}
                    </span>
                  </div>
                  <div className="compta-journee-grid">
                    <div>
                      <span className="label">Opérations</span>
                      <span className="value">{it.nb_operations}</span>
                    </div>
                    <div>
                      <span className="label">Rentrées</span>
                      <span className="value vert compta-montant">
                        <Montant valeur={it.total_rentrees} />
                      </span>
                    </div>
                    <div>
                      <span className="label">Sorties</span>
                      <span className="value rouge compta-montant">
                        <Montant valeur={it.total_sorties} />
                      </span>
                    </div>
                    <div>
                      <span className="label">Solde espèces</span>
                      <span className="value orange compta-montant">
                        <Montant valeur={it.solde_especes} />
                      </span>
                    </div>
                    <div>
                      <span className="label">Solde déclaré</span>
                      <span className="value compta-montant">
                        {it.solde_declare === null || it.solde_declare === undefined
                          ? '—'
                          : <Montant valeur={it.solde_declare} />}
                      </span>
                    </div>
                    <div>
                      <span className="label">Écart</span>
                      <span
                        className={`value compta-montant ${
                          ecartZero
                            ? 'vert'
                            : (ecart === null || ecart === undefined ? '' : 'rouge')
                        }`}
                      >
                        {ecart === null || ecart === undefined
                          ? '—'
                          : <Montant valeur={ecart} />}
                      </span>
                    </div>
                  </div>
                  <span className="compta-journee-cta">
                    <span>Voir les PDV et le détail</span>
                    <span className="compta-journee-chevron" aria-hidden="true">→</span>
                  </span>
                </button>
              );
            })}
          </div>
        )}

        {isFetching && !isLoading && (
          <div className="compta-muted" style={{ marginTop: 8 }}>Mise à jour…</div>
        )}
      </div>

      {selected && (
        <JourneeDetailModal
          superviseurId={selected.superviseur_id}
          superviseurNom={selected.superviseur_nom}
          dateJour={selected.date || dateJour}
          isAdmin={isAdmin}
          onClose={() => setSelected(null)}
          onChanged={() => refetch()}
        />
      )}
    </div>
  );
}

function JourneeDetailModal({
  superviseurId, superviseurNom, dateJour, isAdmin, onClose, onChanged,
}) {
  const [modalDecision, setModalDecision] = useState(null);
  const [motif, setMotif] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);

  const {
    data, isLoading, error: queryError, refetch,
  } = useQuery(
    ['compta-journee-detail', superviseurId, dateJour],
    async () => {
      const { data: res } = await api.get(
        `/compta/journees/${superviseurId}/${dateJour}`,
      );
      return res;
    },
    { refetchOnWindowFocus: false },
  );

  const locked = Boolean(
    data && ['APPROUVEE', 'APPROUVEE_ECART'].includes(data.statut),
  );
  const ecartZero = Boolean(
    data && data.ecart !== null && data.ecart !== undefined
    && Number(data.ecart) === 0,
  );

  const rafraichir = async () => {
    await refetch();
    if (onChanged) onChanged();
  };

  const valider = async (decision, motifTexte) => {
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await api.post(`/compta/journees/${superviseurId}/${dateJour}/valider`, {
        decision,
        motif: motifTexte || null,
      });
      setSuccess('Décision enregistrée.');
      setModalDecision(null);
      setMotif('');
      await rafraichir();
    } catch (e) {
      setError(apiError(e));
    } finally {
      setSaving(false);
    }
  };

  const rouvrir = async () => {
    if (!motif.trim()) {
      setError('Le motif de réouverture est obligatoire.');
      return;
    }
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await api.post(`/compta/journees/${superviseurId}/${dateJour}/rouvrir`, {
        motif: motif.trim(),
      });
      setSuccess('Journée rouverte.');
      setModalDecision(null);
      setMotif('');
      await rafraichir();
    } catch (e) {
      setError(apiError(e));
    } finally {
      setSaving(false);
    }
  };

  const openModal = (decision) => {
    setMotif('');
    setError(null);
    setSuccess(null);
    setModalDecision(decision);
  };

  const confirmModal = () => {
    if (modalDecision === 'ROUVRIR') {
      rouvrir();
      return;
    }
    if (!motif.trim()) {
      setError('Le motif est obligatoire.');
      return;
    }
    valider(modalDecision, motif.trim());
  };

  const modalTitre = modalDecision === 'APPROUVER_ECART'
    ? 'Approuver avec écart'
    : modalDecision === 'REJETER'
      ? 'Rejeter la journée'
      : 'Rouvrir la journée';

  const especes = data?.especes || [];
  const parMode = data?.par_mode || data?.totaux_par_mode || [];
  const pdvGroups = groupEspecesParPdv(especes);
  const totalModeRentrees = parMode.reduce(
    (acc, m) => acc + Number(m.rentrees || 0), 0,
  );
  const totalModeSorties = parMode.reduce(
    (acc, m) => acc + Number(m.sorties || 0), 0,
  );
  const totalModeSolde = totalModeRentrees - totalModeSorties;

  return (
    <>
      <div
        className="compta-modal-overlay compta-journee-overlay"
        onClick={onClose}
      >
        <div
          className="compta-modal compta-journee-modal"
          role="dialog"
          aria-modal="true"
          aria-label={`Détail de la journée de ${superviseurNom || 'superviseur'} du ${fmtDateJour(dateJour)}`}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="compta-modal-head compta-journee-modal-head">
            <div>
              <span className="compta-journee-eyebrow">
                ✅ Validation · journée superviseur
              </span>
              <h2>{superviseurNom || 'Superviseur'} — {fmtDateJour(dateJour)}</h2>
              <p>Détail complet de la journée et des opérations espèces VALIDE.</p>
            </div>
            <button
              type="button"
              className="compta-modal-close"
              onClick={onClose}
              aria-label="Fermer la popup"
            >
              ✕
            </button>
          </div>

          <div className="compta-journee-modal-body">
            {queryError && (
              <ComptaState
                type="error"
                title="Impossible de charger le détail"
                message={apiError(queryError)}
                onRetry={() => refetch()}
              />
            )}

            {isLoading ? (
              <ComptaState
                type="loading"
                title="Chargement du détail…"
                message="Récupération de la journée superviseur."
              />
            ) : !data ? (
              <ComptaState
                type="empty"
                icon="✅"
                title="Détail indisponible"
                message="Aucune journée n’a été trouvée pour ce superviseur."
                onRetry={() => refetch()}
              />
            ) : (
              <>
                <div className="compta-journee-summary">
                  <div>
                    <span className="label">Superviseur</span>
                    <span className="value">
                      {data.superviseur_nom || superviseurNom || '—'}
                    </span>
                  </div>
                  <div>
                    <span className="label">Date</span>
                    <span className="value">
                      {fmtDateJour(data.date || dateJour)}
                    </span>
                  </div>
                  <div>
                    <span className="label">Statut</span>
                    <span className="value">
                      <span
                        className={`compta-badge ${
                          JOURNEE_STATUT_CLASSES[data.statut] || 'compta-badge-gris'
                        }`}
                      >
                        {JOURNEE_STATUT_LABELS[data.statut] || data.statut}
                      </span>
                    </span>
                  </div>
                </div>

                <div className="compta-grid compta-journee-stats">
                  <Stat label="Opérations" value={data.nb_operations} />
                  <Stat
                    label="Total rentrées"
                    value={<Montant valeur={data.total_rentrees} />}
                    tone="vert"
                  />
                  <Stat
                    label="Total sorties"
                    value={<Montant valeur={data.total_sorties} />}
                    tone="rouge"
                  />
                  <Stat
                    label="Solde calculé"
                    value={<Montant valeur={data.solde_especes} />}
                    tone="orange"
                    sub="Rentrées − sorties"
                  />
                  <Stat
                    label="Solde déclaré"
                    value={
                      data.solde_declare === null
                      || data.solde_declare === undefined
                        ? '—'
                        : <Montant valeur={data.solde_declare} />
                    }
                  />
                  <Stat
                    label="Écart"
                    value={
                      data.ecart === null || data.ecart === undefined
                        ? '—'
                        : <Montant valeur={data.ecart} />
                    }
                    tone={
                      ecartZero
                        ? 'vert'
                        : (data.ecart === null || data.ecart === undefined
                          ? ''
                          : 'rouge')
                    }
                    sub="Solde calculé − déclaré"
                  />
                </div>

                {(data.motif || data.valide_par_nom) && (
                  <div className="compta-detail-status">
                    {data.motif && (
                      <span className="compta-muted">Motif : {data.motif}</span>
                    )}
                    {data.valide_par_nom && (
                      <span className="compta-muted">
                        Validée par {data.valide_par_nom}
                        {data.date_validation
                          ? ` · ${fmtDate(data.date_validation)}`
                          : ''}
                      </span>
                    )}
                  </div>
                )}

                <section className="compta-journee-section">
                  <div className="compta-journee-section-head">
                    <h3>Explication du total de la journée</h3>
                    <span className="compta-journee-section-note">
                      Somme des opérations VALIDE, par type et par mode
                    </span>
                  </div>
                  <div className="compta-journee-explain">
                    <div className="compta-journee-explain-types">
                      <div className="compta-journee-explain-line">
                        <span>Total rentrées</span>
                        <span className="value vert compta-montant">
                          <Montant valeur={data.total_rentrees} />
                        </span>
                      </div>
                      <div className="compta-journee-explain-line">
                        <span>− Total sorties</span>
                        <span className="value rouge compta-montant">
                          <Montant valeur={data.total_sorties} />
                        </span>
                      </div>
                      <div className="compta-journee-explain-line is-total">
                        <span>= Solde espèces</span>
                        <span className="value orange compta-montant">
                          <Montant valeur={data.solde_especes} />
                        </span>
                      </div>
                    </div>
                    <div className="table-wrapper compta-journee-mode-table">
                      <table>
                        <thead>
                          <tr>
                            <th>Mode</th>
                            <th>Rentrées</th>
                            <th>Sorties</th>
                            <th>Solde</th>
                          </tr>
                        </thead>
                        <tbody>
                          {parMode.map((m) => (
                            <tr key={m.mode}>
                              <td>{ESPECE_MODE_LABELS[m.mode] || m.mode}</td>
                              <td className="compta-montant">
                                <Montant valeur={m.rentrees} />
                              </td>
                              <td className="compta-montant">
                                <Montant valeur={m.sorties} />
                              </td>
                              <td
                                className="compta-montant"
                                style={{ fontWeight: 700 }}
                              >
                                <Montant valeur={m.montant} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                        {parMode.length > 0 && (
                          <tfoot>
                            <tr>
                              <td>Total</td>
                              <td className="compta-montant">
                                <Montant valeur={totalModeRentrees} />
                              </td>
                              <td className="compta-montant">
                                <Montant valeur={totalModeSorties} />
                              </td>
                              <td
                                className="compta-montant"
                                style={{ fontWeight: 700 }}
                              >
                                <Montant valeur={totalModeSolde} />
                              </td>
                            </tr>
                          </tfoot>
                        )}
                      </table>
                    </div>
                  </div>
                </section>

                <section className="compta-journee-section">
                  <div className="compta-journee-section-head">
                    <h3>PDV visités / opérés ce jour</h3>
                    <span className="compta-journee-section-note">
                      {pdvGroups.length} PDV · {especes.length} opération
                      {especes.length > 1 ? 's' : ''}
                    </span>
                  </div>
                  {pdvGroups.length === 0 ? (
                    <ComptaState
                      type="empty"
                      icon="💵"
                      title="Aucune opération VALIDE"
                      message="Aucune opération espèces validée n’a été enregistrée ce jour."
                    />
                  ) : (
                    <>
                      <div className="compta-journee-pdv-list">
                        {pdvGroups.map((group) => (
                          <div key={group.key} className="compta-journee-pdv">
                            <div className="compta-journee-pdv-head">
                              <div className="compta-pdv-cell">
                                <span className="num">
                                  PDV n° {group.pdv_numero || '—'}
                                </span>
                                <span className="nom">
                                  {group.pdv_nom || 'Nom inconnu'}
                                </span>
                              </div>
                              <div className="compta-journee-pdv-subtotals">
                                <div>
                                  <span className="label">Rentrées</span>
                                  <span className="value vert compta-montant">
                                    <Montant valeur={group.rentrees} />
                                  </span>
                                </div>
                                <div>
                                  <span className="label">Sorties</span>
                                  <span className="value rouge compta-montant">
                                    <Montant valeur={group.sorties} />
                                  </span>
                                </div>
                                <div>
                                  <span className="label">Sous-total</span>
                                  <span className="value orange compta-montant">
                                    <Montant valeur={group.solde} />
                                  </span>
                                </div>
                              </div>
                            </div>
                            <div className="table-wrapper compta-journee-pdv-table">
                              <table>
                                <thead>
                                  <tr>
                                    <th>Type</th>
                                    <th>Montant</th>
                                    <th>Mode</th>
                                    <th>N° reçu</th>
                                    <th>Auteur</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {group.ops.map((op) => (
                                    <tr key={op.id}>
                                      <td>
                                        <span
                                          className={`compta-badge ${
                                            op.type === 'RENTREE'
                                              ? 'compta-badge-vert'
                                              : 'compta-badge-rouge'
                                          }`}
                                        >
                                          {ESPECE_TYPE_LABELS[op.type] || op.type}
                                        </span>
                                      </td>
                                      <td
                                        className="compta-montant"
                                        style={{ fontWeight: 700 }}
                                      >
                                        <Montant valeur={op.montant} />
                                      </td>
                                      <td style={{ whiteSpace: 'nowrap' }}>
                                        {ESPECE_MODE_LABELS[op.mode] || op.mode}
                                        {op.mode === 'BANQUE' && op.nom_banque ? (
                                          <div
                                            className="compta-hint"
                                            style={{ margin: 0 }}
                                          >
                                            {op.nom_banque}
                                          </div>
                                        ) : null}
                                        {op.mode === 'CHEQUE' && op.num_cheque ? (
                                          <div
                                            className="compta-hint"
                                            style={{ margin: 0 }}
                                          >
                                            N° {op.num_cheque}
                                          </div>
                                        ) : null}
                                      </td>
                                      <td style={{ whiteSpace: 'nowrap' }}>
                                        {op.num_recu || '—'}
                                      </td>
                                      <td style={{ whiteSpace: 'nowrap' }}>
                                        {op.auteur_nom || '—'}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </div>
                        ))}
                      </div>

                      <div className="compta-journee-grandtotal">
                        <span className="label">Total de la journée</span>
                        <div className="compta-journee-grandtotal-values">
                          <div>
                            <span className="label">Rentrées</span>
                            <span className="value vert compta-montant">
                              <Montant valeur={data.total_rentrees} />
                            </span>
                          </div>
                          <div>
                            <span className="label">Sorties</span>
                            <span className="value rouge compta-montant">
                              <Montant valeur={data.total_sorties} />
                            </span>
                          </div>
                          <div>
                            <span className="label">Solde espèces</span>
                            <span className="value orange compta-montant">
                              <Montant valeur={data.solde_especes} />
                            </span>
                          </div>
                        </div>
                      </div>
                    </>
                  )}
                </section>

                <section className="compta-journee-section">
                  <div className="compta-journee-section-head">
                    <h3>Historique des actions</h3>
                    <span className="compta-journee-section-note">
                      Journal de la journée
                    </span>
                  </div>
                  {(data.journal || []).length === 0 ? (
                    <ComptaState
                      type="empty"
                      icon="📜"
                      title="Aucune action enregistrée"
                      message="L’historique des validations est vide."
                    />
                  ) : (
                    <div className="compta-audit-list">
                      {(data.journal || []).map((h) => {
                        const motifAudit = h.nouvelle_valeur?.motif
                          || h.nouvelle_valeur?.motif_rouverture;
                        const rejet = h.action === 'VALIDATE'
                          && h.nouvelle_valeur?.statut === 'REJETEE';
                        return (
                          <div key={h.id} className="compta-audit-item">
                            <div className="compta-audit-head">
                              <span
                                className={`compta-badge ${
                                  rejet
                                    ? 'compta-badge-rouge'
                                    : 'compta-badge-orange'
                                }`}
                              >
                                {JOURNEE_AUDIT_LABELS[h.action] || h.action}
                              </span>
                              <span style={{ whiteSpace: 'nowrap' }}>
                                {fmtDate(h.created_at)}
                              </span>
                              <span>{h.auteur_nom || '—'}</span>
                              {motifAudit && (
                                <span>Motif : {motifAudit}</span>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>
              </>
            )}
          </div>

          {data && (
            <div className="compta-journee-modal-footer">
              {error && (
                <div className="compta-error">
                  <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
                  <span>{error}</span>
                </div>
              )}
              {success && (
                <div className="compta-success">
                  <span className="compta-alert-icon" aria-hidden="true">✅</span>
                  <span>{success}</span>
                </div>
              )}
              {!locked && (
                <div className="compta-actions" style={{ marginTop: 0 }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={!ecartZero || saving}
                    title={
                      !ecartZero
                        ? 'Actif uniquement si l’écart est nul'
                        : undefined
                    }
                    onClick={() => valider('APPROUVER', null)}
                  >
                    Approuver
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={saving}
                    onClick={() => openModal('APPROUVER_ECART')}
                  >
                    Approuver avec écart
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={saving}
                    onClick={() => openModal('REJETER')}
                  >
                    Rejeter
                  </button>
                </div>
              )}
              {locked && isAdmin && (
                <div className="compta-actions" style={{ marginTop: 0 }}>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={saving}
                    onClick={() => openModal('ROUVRIR')}
                  >
                    Rouvrir la journée
                  </button>
                </div>
              )}
              {locked && !isAdmin && (
                <div className="compta-hint">
                  Journée verrouillée : seul un administrateur peut la rouvrir.
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {modalDecision && (
        <div
          className="compta-modal-overlay compta-decision-overlay"
          onClick={() => setModalDecision(null)}
        >
          <div
            className="compta-modal narrow"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="compta-modal-head">
              <div>
                <h2>{modalTitre}</h2>
                <p>Le motif est obligatoire et sera journalisé.</p>
              </div>
              <button
                type="button"
                className="compta-modal-close"
                onClick={() => setModalDecision(null)}
                aria-label="Fermer"
              >
                ✕
              </button>
            </div>
            {error && (
              <div className="compta-error">
                <span className="compta-alert-icon" aria-hidden="true">⚠️</span>
                <span>{error}</span>
              </div>
            )}
            <div className="compta-form-grid">
              <div className="field" style={{ gridColumn: 'span 2' }}>
                <label>Motif</label>
                <textarea
                  rows={3}
                  value={motif}
                  onChange={(e) => setMotif(e.target.value)}
                  placeholder="Expliquez la décision…"
                />
              </div>
            </div>
            <div className="compta-actions">
              <button
                type="button"
                className="btn btn-primary"
                onClick={confirmModal}
                disabled={saving}
              >
                {saving ? 'Enregistrement…' : 'Confirmer'}
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setModalDecision(null)}
                disabled={saving}
              >
                Annuler
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Lot 4 — Tableau de bord
// ─────────────────────────────────────────────────────────────────────────────

const normNomCompta = (value) => String(value || '')
  .trim()
  .toLowerCase()
  .replace(/\s+/g, ' ');

const variantesNomCompta = (value) => {
  const base = normNomCompta(value);
  if (!base) return [];
  const parts = base.split(' ');
  const variantes = [base];
  if (parts.length > 1) {
    const rotation = [parts[parts.length - 1], ...parts.slice(0, -1)].join(' ');
    const renverse = [...parts].reverse().join(' ');
    if (!variantes.includes(rotation)) variantes.push(rotation);
    if (!variantes.includes(renverse)) variantes.push(renverse);
  }
  return variantes;
};

const memesNomsCompta = (a, b) => {
  const va = variantesNomCompta(a);
  const vb = variantesNomCompta(b);
  return va.some((v) => vb.includes(v));
};

function DashboardTab() {
  const { user } = useAuthStore();
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const estGestionnaire = role === 'gestionnaire';
  const estSuperviseur = role === 'superviseur';
  const monNom = `${user?.prenom || ''} ${user?.nom || ''}`.trim()
    || user?.email
    || '';

  const gestionnaireDefaut = estGestionnaire ? monNom : '';
  const superviseurDefaut = estSuperviseur ? monNom : '';

  const [gestionnaire, setGestionnaire] = useState(gestionnaireDefaut);
  const [superviseur, setSuperviseur] = useState(superviseurDefaut);

  // Le périmètre imposé (gestionnaire / superviseur connecté) reste toujours
  // synchronisé avec le compte connecté.
  useEffect(() => {
    setGestionnaire(gestionnaireDefaut);
    setSuperviseur(superviseurDefaut);
  }, [gestionnaireDefaut, superviseurDefaut]);

  const filtresQuery = useQuery(
    ['compta-dashboard-filtres'],
    async () => {
      const { data: res } = await api.get('/compta/dashboard/filtres');
      return res;
    },
    { refetchOnWindowFocus: false, staleTime: 60000 },
  );

  const {
    data, isLoading, isFetching, error, refetch,
  } = useQuery(
    ['compta-dashboard', gestionnaire, superviseur],
    async () => {
      const params = {};
      if (gestionnaire) params.gestionnaire = gestionnaire;
      if (superviseur) params.superviseur = superviseur;
      const { data: res } = await api.get('/compta/dashboard', { params });
      return res;
    },
    { refetchOnWindowFocus: false, keepPreviousData: true },
  );

  const gestionnairesDispos = useMemo(() => {
    const base = [...(filtresQuery.data?.gestionnaires || [])];
    if (
      estGestionnaire
      && gestionnaireDefaut
      && !base.some((g) => g.nom_complet === gestionnaireDefaut)
    ) {
      base.unshift({ id: user?.id ?? null, nom_complet: gestionnaireDefaut });
    }
    return base;
  }, [filtresQuery.data, estGestionnaire, gestionnaireDefaut, user?.id]);

  const superviseursDispos = useMemo(() => {
    const vus = new Set();
    const base = [];
    for (const s of filtresQuery.data?.superviseurs || []) {
      if (gestionnaire && !memesNomsCompta(s.gestionnaire, gestionnaire)) continue;
      const cle = normNomCompta(s.nom);
      if (vus.has(cle)) continue;
      vus.add(cle);
      base.push(s);
    }
    if (
      estSuperviseur
      && superviseurDefaut
      && !base.some((s) => s.nom === superviseurDefaut)
    ) {
      base.unshift({ nom: superviseurDefaut, gestionnaire: gestionnaire || null });
    }
    return base;
  }, [filtresQuery.data, gestionnaire, estSuperviseur, superviseurDefaut]);

  // Si le superviseur sélectionné sort du périmètre du gestionnaire choisi,
  // on revient sur « Tous les superviseurs ».
  useEffect(() => {
    if (!superviseur || estSuperviseur || !filtresQuery.data) return;
    const encoreDispo = superviseursDispos.some(
      (s) => memesNomsCompta(s.nom, superviseur),
    );
    if (!encoreDispo) setSuperviseur('');
  }, [superviseur, estSuperviseur, filtresQuery.data, superviseursDispos]);

  const changerGestionnaire = (value) => {
    setGestionnaire(value);
    if (!estSuperviseur) setSuperviseur('');
  };

  const filtresParDefaut = gestionnaire === gestionnaireDefaut
    && superviseur === superviseurDefaut;

  const reinitialiser = () => {
    if (filtresParDefaut) return;
    setGestionnaire(gestionnaireDefaut);
    setSuperviseur(superviseurDefaut);
  };

  const d = data;
  const topCreances = d?.top_creances || [];
  const parSuperviseur = d?.par_superviseur || [];
  const parGestionnaire = d?.par_gestionnaire || [];

  return (
    <div>
      <Legende
        onglet="dashboard"
        titre="Comprendre le tableau de bord"
        texte="Vue d'ensemble du périmètre : ce que les PDV nous doivent (créances, en rouge) et ce que nous leur devons (reliquats, en vert). Les montants UV viennent des relevés importés, les espèces des saisies des superviseurs. Les validations en attente sont les journées que le gestionnaire doit approuver."
      />
      <div className="compta-head-row">
        <div>
          <h2 style={{ margin: 0 }}>Tableau de bord comptable</h2>
          <p className="compta-hint" style={{ margin: '4px 0 0' }}>
            Créances, reliquats, soldes et activité de récupération.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => refetch()}
          disabled={isFetching}
        >
          {isFetching ? 'Actualisation…' : '🔄 Actualiser'}
        </button>
      </div>

      <div className="compta-dash-filters">
        <div className="compta-dash-filter-field">
          <label htmlFor="compta-dash-gestionnaire">Gestionnaire</label>
          <div className="compta-select-wrap">
            <select
              id="compta-dash-gestionnaire"
              className="compta-select"
              value={gestionnaire}
              onChange={(e) => changerGestionnaire(e.target.value)}
              disabled={estGestionnaire}
              aria-label="Filtrer par gestionnaire"
            >
              {!estGestionnaire && (
                <option value="">Tous les gestionnaires</option>
              )}
              {estGestionnaire && gestionnaire === '' && (
                <option value="">{monNom || 'Mon périmètre'}</option>
              )}
              {gestionnaire
                && !gestionnairesDispos.some((g) => g.nom_complet === gestionnaire) && (
                  <option value={gestionnaire}>{gestionnaire}</option>
                )}
              {gestionnairesDispos.map((g, index) => (
                <option
                  key={`${g.id ?? 'nom'}-${g.nom_complet}-${index}`}
                  value={g.nom_complet}
                >
                  {g.nom_complet}
                </option>
              ))}
            </select>
            <span className="compta-select-chevron" aria-hidden="true" />
          </div>
        </div>
        <div className="compta-dash-filter-field">
          <label htmlFor="compta-dash-superviseur">Superviseur</label>
          <div className="compta-select-wrap">
            <select
              id="compta-dash-superviseur"
              className="compta-select"
              value={superviseur}
              onChange={(e) => setSuperviseur(e.target.value)}
              disabled={estSuperviseur}
              aria-label="Filtrer par superviseur"
            >
              {!estSuperviseur && (
                <option value="">Tous les superviseurs</option>
              )}
              {estSuperviseur && superviseur === '' && (
                <option value="">{monNom || 'Mon périmètre'}</option>
              )}
              {superviseur
                && !superviseursDispos.some((s) => s.nom === superviseur) && (
                  <option value={superviseur}>{superviseur}</option>
                )}
              {superviseursDispos.map((s, index) => (
                <option key={`${s.nom}-${index}`} value={s.nom}>
                  {s.nom}
                </option>
              ))}
            </select>
            <span className="compta-select-chevron" aria-hidden="true" />
          </div>
        </div>
      </div>

      <div className="compta-dash-perimetre">
        <span className="compta-dash-perimetre-text">
          <span aria-hidden="true">🎯</span>{' '}
          <strong>
            {`Périmètre : ${gestionnaire || 'Tous les gestionnaires'} / ${superviseur || 'Tous les superviseurs'}`}
          </strong>
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm compta-dash-reset"
          onClick={reinitialiser}
          disabled={filtresParDefaut}
        >
          <span aria-hidden="true">↺</span>{' '}Réinitialiser
        </button>
      </div>

      {filtresQuery.error && (
        <div className="compta-dash-filter-error" role="status">
          ⚠️ Listes de filtres indisponibles : {apiError(filtresQuery.error)}
        </div>
      )}

      {error && (
        <ComptaState
          type="error"
          icon="⚠️"
          title="Impossible de charger le tableau de bord"
          message={apiError(error)}
          onRetry={() => refetch()}
        />
      )}

      {isLoading ? (
        <ComptaState
          type="loading"
          title="Chargement du tableau de bord…"
          message="Récupération des indicateurs comptables."
        />
      ) : !d ? (
        <ComptaState
          type="empty"
          icon="📊"
          title="Données indisponibles"
          message="Aucune donnée comptable n’a été retournée pour votre périmètre."
          onRetry={() => refetch()}
        />
      ) : (
        <>
          <div className="compta-grid compta-kpi-grid">
            <Stat
              label="Créances"
              value={<Montant valeur={d.montant_creances} />}
              tone="rouge"
              sub={`${d.nb_creances ?? 0} PDV`}
              icon="⚠️"
            />
            <Stat
              label="Reliquats"
              value={<Montant valeur={d.montant_avoirs} />}
              tone="vert"
              sub={`${d.nb_avoirs ?? 0} PDV`}
              icon="✅"
            />
            <Stat
              label="Solde UV total"
              value={<Montant valeur={d.solde_uv_total} />}
              tone="orange"
              icon="📈"
            />
            <Stat
              label="Solde espèces total"
              value={<Montant valeur={d.solde_especes_total} />}
              tone="orange"
              icon="💵"
            />
            <Stat
              label="Validations en attente"
              value={d.validations_en_attente ?? 0}
              tone="orange"
              icon="⏳"
            />
            <Stat
              label="Imports en retard"
              value={d.imports_en_retard ?? 0}
              tone={(d.imports_en_retard || 0) > 0 ? 'rouge' : 'vert'}
              icon="🕒"
            />
          </div>

          <div className="compta-banner">
            <span className="compta-alert-icon" aria-hidden="true">🕒</span>
            {d.derniere_transaction ? (
              <span>
                Dernière transaction :{' '}
                <strong>{fmtDate(d.derniere_transaction.date_heure)}</strong>
                {' '}· PDV n°{' '}
                <strong>{d.derniere_transaction.numero_pdv || '—'}</strong>
              </span>
            ) : (
              <span>Dernière transaction : aucune</span>
            )}
          </div>

          <div className="compta-card">
            <h2>Top 10 créances</h2>
            {topCreances.length === 0 ? (
              <ComptaState
                type="empty"
                icon="📉"
                title="Aucune créance"
                message="Aucune créance n’est enregistrée sur ce périmètre."
              />
            ) : (
              <div className="table-wrapper">
                <table>
                  <thead>
                    <tr>
                      <th>PDV</th>
                      <th>Superviseur</th>
                      <th>Gestionnaire</th>
                      <th>Solde UV</th>
                      <th>Jours de créance</th>
                    </tr>
                  </thead>
                  <tbody>
                    {topCreances.map((it) => (
                      <tr key={it.pdv_id} onClick={() => setFichePdv(it)} style={{ cursor: 'pointer' }}
                        title="Cliquer pour voir la fiche du PDV">
                        <td>
                          <div className="compta-pdv-cell">
                            <span className="num">{it.numero_pdv || '—'}</span>
                            <span className="nom">{it.pdv_nom || '—'}</span>
                          </div>
                        </td>
                        <td className="compta-nowrap">{it.superviseur || '—'}</td>
                        <td className="compta-nowrap">{it.gestionnaire || '—'}</td>
                        <td className="compta-montant compta-texte-rouge" style={{ fontWeight: 700 }}>
                          {fmtMontant(it.solde_uv)}
                        </td>
                        <td className="compta-nowrap">
                          {it.jours_creance === null || it.jours_creance === undefined
                            ? '—'
                            : `${it.jours_creance} j`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="compta-dashboard-grid">
            <div className="compta-card">
              <h2>Récupérations par superviseur</h2>
              {parSuperviseur.length === 0 ? (
                <ComptaState
                  type="empty"
                  icon="💵"
                  title="Aucune opération en espèces"
                  message="Aucune récupération n’a été enregistrée par superviseur."
                />
              ) : (
                <div className="table-wrapper">
                  <table>
                    <thead>
                      <tr>
                        <th>Superviseur</th>
                        <th>Rentrées</th>
                        <th>Sorties</th>
                        <th>Opérations</th>
                      </tr>
                    </thead>
                    <tbody>
                      {parSuperviseur.map((it) => (
                        <tr key={it.superviseur || 'non-affecte'}>
                          <td className="compta-nowrap">{it.superviseur || '—'}</td>
                          <td className="compta-montant compta-texte-vert">
                            {fmtMontant(it.rentrees)}
                          </td>
                          <td className="compta-montant compta-texte-rouge">
                            {fmtMontant(it.sorties)}
                          </td>
                          <td className="compta-nowrap">{it.nb_operations ?? 0}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {parGestionnaire.length > 0 && (
              <div className="compta-card">
                <h2>Récupérations par gestionnaire</h2>
                <div className="table-wrapper">
                  <table>
                    <thead>
                      <tr>
                        <th>Gestionnaire</th>
                        <th>Rentrées</th>
                        <th>Sorties</th>
                        <th>Nb PDV</th>
                      </tr>
                    </thead>
                    <tbody>
                      {parGestionnaire.map((it) => (
                        <tr key={it.gestionnaire || 'non-affecte'}>
                          <td className="compta-nowrap">{it.gestionnaire || '—'}</td>
                          <td className="compta-montant compta-texte-vert">
                            {fmtMontant(it.rentrees)}
                          </td>
                          <td className="compta-montant compta-texte-rouge">
                            {fmtMontant(it.sorties)}
                          </td>
                          <td className="compta-nowrap">{it.nb_pdv ?? 0}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Lot 4 — Rapports par superviseur / gestionnaire + export Excel
// ─────────────────────────────────────────────────────────────────────────────

const RAPPORT_COLONNES = [
  { key: 'superviseur', label: 'Superviseur', kind: 'texte' },
  { key: 'gestionnaire', label: 'Gestionnaire', kind: 'texte' },
  { key: 'nb_pdv', label: 'Nb PDV', kind: 'nombre' },
  { key: 'total_envoie', label: 'Total envoyé', kind: 'montant' },
  { key: 'total_retour', label: 'Total retour', kind: 'montant' },
  { key: 'solde_uv', label: 'Solde UV', kind: 'solde' },
  { key: 'total_rentrees', label: 'Rentrées', kind: 'vert' },
  { key: 'total_sorties', label: 'Sorties', kind: 'rouge' },
  { key: 'solde_especes', label: 'Solde espèces', kind: 'solde' },
  { key: 'nb_operations', label: 'Nb opérations', kind: 'nombre' },
  { key: 'nb_journees_approuvees', label: 'Journées approuvées', kind: 'nombre' },
  { key: 'nb_journees_rejetees', label: 'Journées rejetées', kind: 'rouge_nombre' },
];

const RAPPORT_COLONNES_GEST = [
  { key: 'gestionnaire', label: 'Gestionnaire', kind: 'texte' },
  { key: 'superviseur', label: 'Superviseur', kind: 'texte' },
  ...RAPPORT_COLONNES.slice(2),
];

const feuilleRapport = (colonnes, items) => {
  const aoa = [
    colonnes.map((c) => c.label),
    ...items.map((it) => colonnes.map((c) => {
      const v = it[c.key];
      return v === null || v === undefined ? '' : v;
    })),
  ];
  return XLSX.utils.aoa_to_sheet(aoa);
};

function RapportCellule({ colonne, item }) {
  const valeur = item[colonne.key];
  if (colonne.kind === 'texte') {
    return <td className="compta-nowrap">{valeur || '—'}</td>;
  }
  if (colonne.kind === 'nombre') {
    return <td className="compta-nowrap">{valeur ?? 0}</td>;
  }
  if (colonne.kind === 'rouge_nombre') {
    return (
      <td className={`compta-nowrap${Number(valeur || 0) > 0 ? ' compta-texte-rouge' : ''}`}>
        {valeur ?? 0}
      </td>
    );
  }
  let classe = 'compta-montant';
  if (colonne.kind === 'vert') classe += ' compta-texte-vert';
  else if (colonne.kind === 'rouge') classe += ' compta-texte-rouge';
  else if (colonne.kind === 'solde') {
    if (Number(valeur || 0) > 0) classe += ' compta-texte-rouge';
    else if (Number(valeur || 0) < 0) classe += ' compta-texte-vert';
  }
  return <td className={classe}>{fmtMontant(valeur)}</td>;
}

function RapportTable({ colonnes, items }) {
  if (items.length === 0) {
    return (
      <ComptaState
        type="empty"
        icon="📈"
        title="Aucune donnée sur la période"
        message="Aucun agrégat comptable n’est disponible pour ces dates."
      />
    );
  }
  return (
    <div className="table-wrapper">
      <table>
        <thead>
          <tr>
            {colonnes.map((c) => <th key={c.key}>{c.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {items.map((it, index) => (
            <tr key={`${it.superviseur || ''}-${it.gestionnaire || ''}-${index}`}>
              {colonnes.map((c) => (
                <RapportCellule key={c.key} colonne={c} item={it} />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RapportsTab() {
  const { user } = useAuthStore();
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const canGestionnaires = FULL_ACCESS_ROLES.includes(role);
  const [depuis, setDepuis] = useState(firstDayOfMonthISO());
  const [jusquA, setJusquA] = useState(todayISO());

  const supQuery = useQuery(
    ['compta-rapport-superviseurs', depuis, jusquA],
    async () => {
      const { data } = await api.get('/compta/rapports/superviseurs', {
        params: { depuis, jusqu_a: jusquA },
      });
      return data;
    },
    { keepPreviousData: true, refetchOnWindowFocus: false },
  );

  const gestQuery = useQuery(
    ['compta-rapport-gestionnaires', depuis, jusquA],
    async () => {
      const { data } = await api.get('/compta/rapports/gestionnaires', {
        params: { depuis, jusqu_a: jusquA },
      });
      return data;
    },
    {
      enabled: canGestionnaires,
      keepPreviousData: true,
      refetchOnWindowFocus: false,
    },
  );

  const supItems = supQuery.data?.items || [];
  const gestItems = gestQuery.data?.items || [];

  const exporter = () => {
    const classeur = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(
      classeur,
      feuilleRapport(RAPPORT_COLONNES, supItems),
      'Par superviseur',
    );
    if (canGestionnaires) {
      XLSX.utils.book_append_sheet(
        classeur,
        feuilleRapport(RAPPORT_COLONNES_GEST, gestItems),
        'Par gestionnaire',
      );
    }
    XLSX.writeFile(
      classeur,
      `rapport-comptabilite-${depuis}_${jusquA}.xlsx`,
    );
  };

  return (
    <div>
      <Legende
        onglet="rapports"
        titre="Comprendre les rapports"
        texte="Synthèse par superviseur et par gestionnaire sur une période : mouvements UV, rentrées et sorties espèces, journées approuvées ou rejetées. Exportable en Excel."
      />
      <div className="compta-card">
        <div className="compta-head-row">
          <div>
            <h2 style={{ margin: 0 }}>Rapports comptables</h2>
            <p className="compta-hint" style={{ margin: '4px 0 0' }}>
              Agrégats UV, espèces et journées sur la période sélectionnée.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={exporter}
          >
            ⬇️ Export Excel
          </button>
        </div>

        <div className="compta-filters">
          <div className="field">
            <label>Depuis</label>
            <input
              type="date"
              value={depuis}
              onChange={(e) => setDepuis(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Jusqu’à</label>
            <input
              type="date"
              value={jusquA}
              onChange={(e) => setJusquA(e.target.value)}
            />
          </div>
        </div>

        {supQuery.error && (
          <ComptaState
            type="error"
            title="Impossible de charger le rapport par superviseur"
            message={apiError(supQuery.error)}
            onRetry={() => supQuery.refetch()}
          />
        )}
        {canGestionnaires && gestQuery.error && (
          <ComptaState
            type="error"
            title="Impossible de charger le rapport par gestionnaire"
            message={apiError(gestQuery.error)}
            onRetry={() => gestQuery.refetch()}
          />
        )}

        <h3>Par superviseur</h3>
        {supQuery.isLoading ? (
          <ComptaState
            type="loading"
            title="Chargement du rapport…"
            message="Agrégation des données par superviseur."
          />
        ) : (
          <RapportTable colonnes={RAPPORT_COLONNES} items={supItems} />
        )}

        {canGestionnaires && (
          <>
            <h3 style={{ marginTop: 18 }}>Par gestionnaire</h3>
            {gestQuery.isLoading ? (
              <ComptaState
                type="loading"
                title="Chargement du rapport…"
                message="Agrégation des données par gestionnaire."
              />
            ) : (
              <RapportTable colonnes={RAPPORT_COLONNES_GEST} items={gestItems} />
            )}
          </>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Lot 4 — Journal d'audit (admin)
// ─────────────────────────────────────────────────────────────────────────────

function AuditTab() {
  const [tableFilter, setTableFilter] = useState('');
  const [actionFilter, setActionFilter] = useState('');
  const [depuis, setDepuis] = useState('');
  const [jusquA, setJusquA] = useState('');
  const [page, setPage] = useState(0);
  const limit = 50;

  const {
    data, isLoading, isFetching, error, refetch,
  } = useQuery(
    ['compta-audit', tableFilter, actionFilter, depuis, jusquA, page],
    async () => {
      const params = { skip: page * limit, limit };
      if (tableFilter) params.table = tableFilter;
      if (actionFilter) params.action = actionFilter;
      if (depuis) params.depuis = depuis;
      if (jusquA) params.jusqu_a = jusquA;
      const { data: res } = await api.get('/compta/audit', { params });
      return res;
    },
    { keepPreviousData: true, refetchOnWindowFocus: false },
  );

  const items = data?.items || [];
  const count = data?.count || 0;
  const totalPages = Math.max(1, Math.ceil(count / limit));

  return (
    <div className="compta-card">
      <Legende
        onglet="audit"
        titre="Comprendre le journal d'audit"
        texte="Historique de toutes les actions (création, modification, validation, annulation, réouverture) avec l'auteur, la date et les valeurs avant/après."
      />
      <div className="compta-head-row">
        <div>
          <h2 style={{ margin: 0 }}>Journal d'audit</h2>
          <p className="compta-hint" style={{ margin: '4px 0 0' }}>
            Créations, modifications, validations et annulations comptables.
          </p>
        </div>
      </div>

      <div className="compta-filters">
        <div className="field">
          <label>Table</label>
          <select
            value={tableFilter}
            onChange={(e) => {
              setTableFilter(e.target.value);
              setPage(0);
            }}
          >
            <option value="">Toutes</option>
            <option value="compta_especes">Opérations espèces</option>
            <option value="compta_journees">Journées superviseur</option>
            <option value="compta_caisse_soldes_initiaux">Soldes initiaux caisse</option>
            <option value="compta_caisse_mouvements">Mouvements de caisse</option>
          </select>
        </div>
        <div className="field">
          <label>Action</label>
          <select
            value={actionFilter}
            onChange={(e) => {
              setActionFilter(e.target.value);
              setPage(0);
            }}
          >
            <option value="">Toutes</option>
            <option value="CREATE">Création</option>
            <option value="UPDATE">Modification</option>
            <option value="VALIDATE">Validation</option>
            <option value="CANCEL">Annulation</option>
            <option value="ADMIN_OVERRIDE">Override admin</option>
            <option value="REOPEN">Réouverture</option>
          </select>
        </div>
        <div className="field">
          <label>Depuis</label>
          <input
            type="date"
            value={depuis}
            onChange={(e) => {
              setDepuis(e.target.value);
              setPage(0);
            }}
          />
        </div>
        <div className="field">
          <label>Jusqu’à</label>
          <input
            type="date"
            value={jusquA}
            onChange={(e) => {
              setJusquA(e.target.value);
              setPage(0);
            }}
          />
        </div>
      </div>

      {error && (
        <ComptaState
          type="error"
          title="Impossible de charger le journal d’audit"
          message={apiError(error)}
          onRetry={() => refetch()}
        />
      )}

      {isLoading ? (
        <ComptaState
          type="loading"
          title="Chargement du journal…"
          message="Récupération des entrées d’audit."
        />
      ) : items.length === 0 ? (
        <ComptaState
          type="empty"
          icon="📜"
          title="Aucune entrée d’audit"
          message="Aucune action ne correspond à ces filtres."
          onRetry={() => refetch()}
        />
      ) : (
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Auteur</th>
                <th>Table</th>
                <th>Action</th>
                <th>Enregistrement</th>
                <th>Ancienne valeur</th>
                <th>Nouvelle valeur</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it) => {
                const ancienne = resumeValeurAudit(it.ancienne_valeur);
                const nouvelle = resumeValeurAudit(it.nouvelle_valeur);
                return (
                  <tr key={it.id}>
                    <td className="compta-nowrap">{fmtDate(it.created_at)}</td>
                    <td className="compta-nowrap">{it.auteur_nom || '—'}</td>
                    <td className="compta-nowrap">
                      {AUDIT_TABLE_LABELS[it.table_nom] || it.table_nom}
                      <div className="compta-hint" style={{ margin: 0 }}>
                        {it.table_nom}
                      </div>
                    </td>
                    <td className="compta-nowrap">
                      <span className={`compta-badge ${auditActionClass(it.action)}`}>
                        {AUDIT_ACTION_LABELS[it.action] || it.action}
                      </span>
                    </td>
                    <td className="compta-nowrap">#{it.enregistrement_id}</td>
                    <td>
                      <span className="compta-resume" title={ancienne}>{ancienne}</span>
                    </td>
                    <td>
                      <span className="compta-resume" title={nouvelle}>{nouvelle}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="compta-pagination">
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={page <= 0}
          onClick={() => setPage((p) => Math.max(0, p - 1))}
        >
          Précédent
        </button>
        <span>
          Page {Math.min(page + 1, totalPages)} / {totalPages} · {count} entrée(s)
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={page + 1 >= totalPages}
          onClick={() => setPage((p) => p + 1)}
        >
          Suivant
        </button>
        {isFetching && !isLoading && <span>Mise à jour…</span>}
      </div>
    </div>
  );
}
