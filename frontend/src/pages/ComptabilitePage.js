import React, { useState, useEffect, useMemo } from 'react';
import { useQuery } from 'react-query';
import api from '../services/api';
import './ComptabilitePage.css';

// ─────────────────────────────────────────────────────────────────────────────
// Helpers d'affichage
// ─────────────────────────────────────────────────────────────────────────────

const fmtMontant = (value) => {
  const n = Number(value || 0);
  return new Intl.NumberFormat('fr-FR').format(Number.isFinite(n) ? n : 0);
};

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

function Stat({ label, value, tone }) {
  return (
    <div className="compta-stat">
      <span className="label">{label}</span>
      <span className={`value${tone ? ` ${tone}` : ''}`}>{value}</span>
    </div>
  );
}

function BadgeCouleur({ couleur }) {
  const cls = couleur === 'ROUGE'
    ? 'compta-badge-rouge'
    : couleur === 'VERT'
      ? 'compta-badge-vert'
      : 'compta-badge-gris';
  const label = couleur === 'ROUGE' ? 'Créance' : couleur === 'VERT' ? 'Avoir' : 'Équilibré';
  return <span className={`compta-badge ${cls}`}>{couleur} · {label}</span>;
}

// ─────────────────────────────────────────────────────────────────────────────
// Page
// ─────────────────────────────────────────────────────────────────────────────

export default function ComptabilitePage() {
  const [activeTab, setActiveTab] = useState('import');

  const tabs = [
    { id: 'import', label: '📥 Import' },
    { id: 'transactions', label: '📋 Transactions UV' },
    { id: 'soldes', label: '💰 Soldes PDV' },
    { id: 'inconnus', label: '⚠️ Numéros à rattacher' },
  ];

  return (
    <div className="compta-page">
      <div className="compta-header">
        <div>
          <h1>💰 Comptabilité</h1>
          <p>Relevés UV des PDV — import Excel, transactions, soldes et numéros à rattacher</p>
        </div>
      </div>

      <div className="tabs-container compta-tabs">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`tab-btn ${activeTab === t.id ? 'active' : ''}`}
            onClick={() => setActiveTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {activeTab === 'import' && <ImportTab />}
      {activeTab === 'transactions' && <TransactionsTab />}
      {activeTab === 'soldes' && <SoldesTab />}
      {activeTab === 'inconnus' && <InconnusTab />}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Onglet Import
// ─────────────────────────────────────────────────────────────────────────────

function ImportTab() {
  const [file, setFile] = useState(null);
  const [apercu, setApercu] = useState(null);
  const [result, setResult] = useState(null);
  const [remplacer, setRemplacer] = useState(false);
  const [loading, setLoading] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState(null);
  const [inputKey, setInputKey] = useState(0);

  const { data: importsData, refetch: refetchImports } = useQuery(
    ['compta-imports'],
    async () => {
      const { data } = await api.get('/compta/imports');
      return data;
    },
    { refetchOnWindowFocus: false },
  );

  const imports = importsData?.items || [];
  const dernierParGestionnaire = importsData?.derniere_date_import_par_gestionnaire || [];

  const onFileChange = (e) => {
    const f = e.target.files?.[0] || null;
    setFile(f);
    setApercu(null);
    setResult(null);
    setError(null);
    setRemplacer(false);
  };

  const analyser = async () => {
    if (!file) {
      setError('Sélectionnez d’abord un fichier Excel (.xlsx).');
      return;
    }
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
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
    setConfirming(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('mode', remplacer ? 'remplacer' : 'ajouter');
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

  return (
    <>
      <div className="compta-card">
        <h2>Importer un relevé UV (Excel)</h2>
        <p className="compta-hint">
          Colonnes attendues : <strong>Numéro</strong>, <strong>Date et Heure</strong>,{' '}
          <strong>Partie correspondante</strong> (n° PDV), <strong>Débit</strong> (ENVOIE),{' '}
          <strong>Crédit</strong> (RETOUR). Le solde UV = ENVOIE − RETOUR.
        </p>

        <div className="compta-actions">
          <input
            key={inputKey}
            type="file"
            accept=".xlsx,.xlsm"
            className="compta-file-input"
            onChange={onFileChange}
          />
          <button
            type="button"
            className="btn btn-primary"
            onClick={analyser}
            disabled={loading || !file}
          >
            {loading ? 'Analyse…' : 'Analyser'}
          </button>
        </div>

        {error && <div className="compta-error">{error}</div>}

        {result && (
          <div className="compta-success">
            ✅ Import #{result.import_id} enregistré ({result.mode}) :{' '}
            {result.nb_valides} ligne(s) valide(s), {result.nb_doublons} doublon(s),{' '}
            {result.nb_inconnus} inconnu(s), {result.nb_remplacees} remplacée(s).
            {result.nb_erreurs > 0 && ` ${result.nb_erreurs} ligne(s) en erreur ignorée(s).`}
          </div>
        )}

        {apercu && (
          <>
            {apercu.deja_importe && (
              <div className="compta-warning">
                ⚠️ Ce fichier a déjà été importé
                {apercu.import_existant_id ? ` (import #${apercu.import_existant_id})` : ''}.
                Cochez « Remplacer l’import du jour » pour le réimporter.
              </div>
            )}

            <div className="compta-grid">
              <Stat label="Lignes du fichier" value={fmtMontant(apercu.nb_lignes)} />
              <Stat label="Valides" value={fmtMontant(apercu.nb_valides)} tone="vert" />
              <Stat label="Doublons" value={fmtMontant(apercu.nb_doublons)} tone="orange" />
              <Stat label="Inconnus" value={fmtMontant(apercu.nb_inconnus)} tone="rouge" />
              <Stat label="Erreurs" value={fmtMontant(apercu.nb_erreurs)} tone="rouge" />
              {horsPerimetre > 0 && (
                <Stat label="Hors périmètre" value={fmtMontant(horsPerimetre)} tone="rouge" />
              )}
            </div>

            <p className="compta-hint">
              Période : <strong>{fmtDate(apercu.periode_debut)}</strong> →{' '}
              <strong>{fmtDate(apercu.periode_fin)}</strong>
              {apercu.hash ? ` · hash ${apercu.hash.slice(0, 12)}…` : ''}
            </p>

            {horsPerimetre > 0 && (
              <div className="compta-error">
                {horsPerimetre} ligne(s) concernent des PDV hors de votre périmètre.
                L’import sera refusé : corrigez le fichier avant de confirmer.
              </div>
            )}

            <div className="compta-actions">
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={remplacer}
                  onChange={(e) => setRemplacer(e.target.checked)}
                  disabled={confirming}
                />
                Remplacer l’import du jour
              </label>
              <button
                type="button"
                className="btn btn-primary"
                onClick={confirmer}
                disabled={confirming || horsPerimetre > 0}
              >
                {confirming ? 'Enregistrement…' : 'Confirmer l’import'}
              </button>
            </div>

            {apercu.exemples?.length > 0 && (
              <>
                <h3 style={{ marginTop: 18 }}>5 exemples de lignes</h3>
                <div className="table-wrapper">
                  <table>
                    <thead>
                      <tr>
                        <th>Ligne</th>
                        <th>N°</th>
                        <th>N° PDV</th>
                        <th>PDV</th>
                        <th>Date et heure</th>
                        <th>Envoie</th>
                        <th>Retour</th>
                        <th>Solde UV</th>
                        <th>Statut</th>
                      </tr>
                    </thead>
                    <tbody>
                      {apercu.exemples.map((ex) => (
                        <tr key={`${ex.ligne}-${ex.numero_pdv}-${ex.date_heure}`}>
                          <td>{ex.ligne}</td>
                          <td>{ex.numero ?? '—'}</td>
                          <td style={{ fontWeight: 700 }}>{ex.numero_pdv}</td>
                          <td>{ex.pdv_nom || (ex.statut === 'INCONNU' ? 'Numéro inconnu' : '—')}</td>
                          <td style={{ whiteSpace: 'nowrap' }}>{fmtDate(ex.date_heure)}</td>
                          <td className="compta-montant">{fmtMontant(ex.envoie)}</td>
                          <td className="compta-montant">{fmtMontant(ex.retour)}</td>
                          <td className="compta-montant">{fmtMontant(ex.solde_uv)}</td>
                          <td>
                            <span className={`compta-badge ${ex.statut === 'INCONNU' ? 'compta-badge-rouge' : ex.statut === 'DOUBLON' ? 'compta-badge-orange' : 'compta-badge-vert'}`}>
                              {ex.statut}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            {apercu.inconnus?.length > 0 && (
              <>
                <h3 style={{ marginTop: 18 }}>Numéros de PDV inconnus (quarantaine)</h3>
                <p className="compta-hint">
                  Ces lignes ne sont pas ignorées : elles sont stockées en quarantaine et
                  n’entrent dans les soldes qu’après rattachement à un PDV.
                </p>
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
                      </tr>
                    </thead>
                    <tbody>
                      {apercu.inconnus.map((inc) => (
                        <tr key={inc.numero}>
                          <td style={{ fontWeight: 700 }}>{inc.numero}</td>
                          <td>{inc.nb_lignes}</td>
                          <td className="compta-montant">{fmtMontant(inc.total_envoie)}</td>
                          <td className="compta-montant">{fmtMontant(inc.total_retour)}</td>
                          <td className="compta-montant">{fmtMontant(inc.solde_uv)}</td>
                          <td style={{ whiteSpace: 'nowrap' }}>
                            {fmtDate(inc.periode_debut)} → {fmtDate(inc.periode_fin)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            {apercu.erreurs?.length > 0 && (
              <>
                <h3 style={{ marginTop: 18 }}>Lignes en erreur ({apercu.nb_erreurs})</h3>
                <ul className="compta-erreurs">
                  {apercu.erreurs.slice(0, 50).map((msg, i) => (
                    <li key={`err-${i}`}>{msg}</li>
                  ))}
                </ul>
              </>
            )}
          </>
        )}
      </div>

      <div className="compta-card">
        <h2>Historique des imports</h2>
        {dernierParGestionnaire.length > 0 && (
          <p className="compta-hint">
            Dernier import par gestionnaire :{' '}
            {dernierParGestionnaire.map((d) => (
              <span key={`${d.gestionnaire_id}-${d.derniere_date_import}`} style={{ marginRight: 12 }}>
                <strong>{d.gestionnaire_nom || `#${d.gestionnaire_id}`}</strong>{' '}
                {fmtDate(d.derniere_date_import)}
              </span>
            ))}
          </p>
        )}
        {imports.length === 0 ? (
          <div className="compta-muted">Aucun import enregistré pour le moment.</div>
        ) : (
          <div className="table-wrapper">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Fichier</th>
                  <th>Gestionnaire</th>
                  <th>Période</th>
                  <th>Lignes</th>
                  <th>Doublons</th>
                  <th>Inconnus</th>
                  <th>Remplacées</th>
                  <th>Statut</th>
                </tr>
              </thead>
              <tbody>
                {imports.map((imp) => (
                  <tr key={imp.id}>
                    <td style={{ whiteSpace: 'nowrap' }}>{fmtDate(imp.date_import)}</td>
                    <td>{imp.fichier_nom || '—'}</td>
                    <td>{imp.gestionnaire_nom || imp.created_by_nom || '—'}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {imp.periode_debut ? fmtDate(imp.periode_debut) : '—'}
                      {imp.periode_fin ? ` → ${fmtDate(imp.periode_fin)}` : ''}
                    </td>
                    <td className="compta-montant">{fmtMontant(imp.nb_lignes)}</td>
                    <td className="compta-montant">{fmtMontant(imp.nb_doublons)}</td>
                    <td className="compta-montant">{fmtMontant(imp.nb_inconnus)}</td>
                    <td className="compta-montant">{fmtMontant(imp.nb_remplacees)}</td>
                    <td>
                      <span className={`compta-badge ${imp.statut === 'ERREUR' ? 'compta-badge-rouge' : imp.statut === 'REMPLACE' ? 'compta-badge-orange' : 'compta-badge-vert'}`}>
                        {imp.statut}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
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

  const { data, isLoading, isFetching, error } = useQuery(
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

  return (
    <div className="compta-card">
      <div className="compta-banner">
        {last
          ? `Dernière transaction : ${fmtDate(last.date_heure)} · PDV ${last.numero_pdv}${last.pdv_nom ? ` (${last.pdv_nom})` : ''}`
          : 'Dernière transaction : aucune transaction UV enregistrée'}
      </div>

      <div className="compta-filters">
        <div className="field">
          <label>Recherche (n° PDV ou nom)</label>
          <input
            type="text"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Ex. 1234 ou Kiosque…"
          />
        </div>
        <div className="field" style={{ minWidth: 150 }}>
          <label>Sens</label>
          <select value={sens} onChange={(e) => setSens(e.target.value)}>
            <option value="">Tous</option>
            <option value="ENVOIE">ENVOIE (débit)</option>
            <option value="RETOUR">RETOUR (crédit)</option>
          </select>
        </div>
        <div className="field">
          <label>Depuis</label>
          <input type="date" value={depuis} onChange={(e) => setDepuis(e.target.value)} />
        </div>
        <div className="field">
          <label>Jusqu’à</label>
          <input type="date" value={jusquA} onChange={(e) => setJusquA(e.target.value)} />
        </div>
      </div>

      {error && <div className="compta-error">{apiError(error)}</div>}

      {isLoading ? (
        <div className="compta-muted">Chargement des transactions…</div>
      ) : items.length === 0 ? (
        <div className="compta-muted">Aucune transaction UV pour ces filtres.</div>
      ) : (
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Date et heure</th>
                <th>N° PDV</th>
                <th>PDV</th>
                <th>Envoie</th>
                <th>Retour</th>
                <th>Solde UV</th>
                <th>Gestionnaire</th>
                <th>Superviseur</th>
                <th>Zone</th>
              </tr>
            </thead>
            <tbody>
              {items.map((l) => (
                <tr key={l.id}>
                  <td style={{ whiteSpace: 'nowrap' }}>{fmtDate(l.date_heure)}</td>
                  <td style={{ fontWeight: 700 }}>{l.numero_pdv}</td>
                  <td>{l.pdv_nom || '—'}</td>
                  <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(l.envoie)}</td>
                  <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(l.retour)}</td>
                  <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(l.solde_uv)}</td>
                  <td>{l.gestionnaire || '—'}</td>
                  <td>{l.superviseur || '—'}</td>
                  <td>{l.zone || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="compta-pagination">
        {isFetching && !isLoading && <span>Mise à jour…</span>}
        <span>
          {count} ligne(s) · page {page + 1} / {totalPages}
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => setPage((p) => Math.max(0, p - 1))}
          disabled={page <= 0}
        >
          ← Précédent
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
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
  const [search, setSearch] = useState('');
  const [selectedPdv, setSelectedPdv] = useState(null);

  const { data, isLoading, error } = useQuery(
    ['compta-soldes'],
    async () => {
      const { data: res } = await api.get('/compta/soldes');
      return res;
    },
    { refetchOnWindowFocus: false },
  );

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
      <div className="compta-card">
        <div className="compta-head-row">
          <div>
            <h2 style={{ margin: 0 }}>Soldes UV par PDV</h2>
            <p className="compta-hint" style={{ margin: '4px 0 0' }}>
              Triés par solde décroissant (créances d’abord). Rouge = créance, vert = avoir.
            </p>
          </div>
          <input
            type="text"
            className="compta-search-input"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Rechercher (2 chiffres ou plus) : n°, PDV, zone…"
          />
        </div>

        {search.trim().length === 1 && (
          <div className="compta-hint">Saisissez au moins 2 chiffres pour filtrer.</div>
        )}

        {error && <div className="compta-error">{apiError(error)}</div>}

        {isLoading ? (
          <div className="compta-muted">Chargement des soldes…</div>
        ) : filtered.length === 0 ? (
          <div className="compta-muted">
            {items.length === 0 ? 'Aucun PDV dans votre périmètre.' : 'Aucun PDV ne correspond à cette recherche.'}
          </div>
        ) : (
          <>
            <p className="compta-hint">
              {filtered.length} PDV affiché(s){term.length >= 2 ? ` sur ${items.length}` : ''}.
            </p>
            <div className="table-wrapper">
              <table>
                <thead>
                  <tr>
                    <th>PDV</th>
                    <th>Zone</th>
                    <th>Superviseur</th>
                    <th>Total envoie</th>
                    <th>Total retour</th>
                    <th>Solde UV</th>
                    <th>Couleur</th>
                    <th>Ancienneté</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((it) => (
                    <tr key={it.pdv_id}>
                      <td>
                        <div className="compta-pdv-cell">
                          <span className="num">{it.numero_pdv}</span>
                          <span className="nom">{it.pdv_nom}</span>
                          {it.gestionnaire ? (
                            <span className="nom">Gest. {it.gestionnaire}</span>
                          ) : null}
                        </div>
                      </td>
                      <td>{it.zone || '—'}</td>
                      <td>{it.superviseur || '—'}</td>
                      <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(it.total_envoie)}</td>
                      <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(it.total_retour)}</td>
                      <td className="compta-montant" style={{ whiteSpace: 'nowrap', fontWeight: 800 }}>{fmtMontant(it.solde_uv)}</td>
                      <td><BadgeCouleur couleur={it.couleur} /></td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        {it.jours_creance === null || it.jours_creance === undefined
                          ? '—'
                          : `${it.jours_creance} j`}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setSelectedPdv(it)}
                        >
                          Mouvements
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      {selectedPdv && (
        <MouvementsModal pdv={selectedPdv} onClose={() => setSelectedPdv(null)} />
      )}
    </>
  );
}

function MouvementsModal({ pdv, onClose }) {
  const { data, isLoading, error } = useQuery(
    ['compta-mouvements', pdv.pdv_id],
    async () => {
      const { data: res } = await api.get(`/compta/pdv/${pdv.pdv_id}/mouvements`);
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
            <h2>Mouvements — PDV {data?.numero_pdv || pdv.numero_pdv}</h2>
            <p>{data?.pdv_nom || pdv.pdv_nom}{data?.zone ? ` · ${data.zone}` : ''}</p>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            ✕ Fermer
          </button>
        </div>

        {error && <div className="compta-error">{apiError(error)}</div>}

        {isLoading ? (
          <div className="compta-muted">Chargement des mouvements…</div>
        ) : (
          <>
            <div className="compta-grid">
              <Stat label="Total envoie" value={fmtMontant(data?.total_envoie)} />
              <Stat label="Total retour" value={fmtMontant(data?.total_retour)} />
              <Stat
                label="Solde UV"
                value={fmtMontant(data?.solde_uv)}
                tone={(data?.solde_uv || 0) > 0 ? 'rouge' : (data?.solde_uv || 0) < 0 ? 'vert' : ''}
              />
              <Stat label="Lignes" value={fmtMontant(data?.count)} />
            </div>

            {items.length === 0 ? (
              <div className="compta-muted">Aucun mouvement UV pour ce PDV.</div>
            ) : (
              <div className="table-wrapper">
                <table>
                  <thead>
                    <tr>
                      <th>Date et heure</th>
                      <th>N°</th>
                      <th>Envoie</th>
                      <th>Retour</th>
                      <th>Solde UV</th>
                      <th>Import</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((l) => (
                      <tr key={l.id}>
                        <td style={{ whiteSpace: 'nowrap' }}>{fmtDate(l.date_heure)}</td>
                        <td>{l.numero_pdv}</td>
                        <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(l.envoie)}</td>
                        <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(l.retour)}</td>
                        <td className="compta-montant" style={{ whiteSpace: 'nowrap' }}>{fmtMontant(l.solde_uv)}</td>
                        <td>#{l.import_id}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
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
      <div className="compta-card">
        <h2>Numéros de PDV à rattacher</h2>
        <p className="compta-hint">
          Ces numéros ne correspondent à aucun PDV connu. Les lignes sont conservées en
          quarantaine et n’entrent pas dans les soldes tant qu’elles ne sont pas rattachées.
        </p>

        {error && <div className="compta-error">{apiError(error)}</div>}

        {isLoading ? (
          <div className="compta-muted">Chargement des numéros inconnus…</div>
        ) : groups.length === 0 ? (
          <div className="compta-muted">Aucun numéro inconnu à rattacher. 🎉</div>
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
              {group.nb_lignes} ligne(s) en quarantaine · envoie {fmtMontant(group.total_envoie)} ·
              retour {fmtMontant(group.total_retour)}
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
