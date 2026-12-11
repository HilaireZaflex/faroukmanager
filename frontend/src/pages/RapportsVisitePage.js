import React, { useEffect, useMemo, useState } from 'react';
import { useInfiniteQuery, useQuery } from 'react-query';
import { Link } from 'react-router-dom';
import api from '../services/api';
import useAuthStore from '../store/authStore';
import './RapportsVisitePage.css';

// ─── Constantes ──────────────────────────────────────────────────────────────
const PAGE_SIZE = 100;
const ROLES_ENCADREMENT = ['admin', 'manager', 'rc', 'conformite'];

const TYPES = [
  { value: '', label: 'Tous les types' },
  { value: 'URGENCE', label: 'Urgence' },
  { value: 'INACTIF', label: 'PDV inactif' },
  { value: 'AUTRE', label: 'Autre' },
];

const TYPE_STYLES = {
  URGENCE: { color: '#ff4757', bg: 'rgba(255,71,87,0.13)' },
  INACTIF: { color: '#ffa502', bg: 'rgba(255,165,2,0.13)' },
  AUTRE: { color: '#4a9eff', bg: 'rgba(74,158,255,0.13)' },
};

const ROLE_LABELS = {
  admin: 'Administrateur',
  manager: 'Manager',
  superviseur: 'Superviseur',
  gestionnaire: 'Gestionnaire',
  developpeur: 'Développeur',
  teleconseillere: 'Téléconseillère',
  rc: 'Resp. commercial',
  conformite: 'Conformité',
  commercial: 'Commercial',
};

// ─── Helpers d'affichage ─────────────────────────────────────────────────────
const normaliserTexte = (valeur) => String(valeur || '')
  .normalize('NFD')
  .replace(/[\u0300-\u036f]/g, '')
  .toLowerCase()
  .trim();

const formatDate = (iso) => {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('fr-FR', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  });
};

const coordonnee = (valeur) => {
  const nombre = Number(valeur);
  return Number.isFinite(nombre) ? nombre.toFixed(5) : null;
};

const roleLabel = (role) => {
  const cle = String(role || '').toLowerCase().replace('userrole.', '');
  return ROLE_LABELS[cle] || (cle ? cle.charAt(0).toUpperCase() + cle.slice(1) : '—');
};

// ─── Export CSV (côté client, séparateur « ; ») ───────────────────────────────
const echapperCsv = (valeur) => {
  const texte = valeur === null || valeur === undefined ? '' : String(valeur);
  // Le séparateur est « ; » : on protège aussi les retours à la ligne et guillemets.
  return /[;"\r\n]/.test(texte) ? `"${texte.replace(/"/g, '""')}"` : texte;
};

const construireCsv = (lignes) => {
  const entetes = [
    'Date', 'PDV', 'N° PDV', 'Zone', 'Quartier', 'Superviseur',
    'Gestionnaire', 'Auteur', 'Type', 'Commentaire', 'Latitude', 'Longitude',
  ];
  const corps = lignes.map((visite) => [
    formatDate(visite.created_at),
    visite.pdv_nom || '',
    visite.numero_pdv || '',
    visite.zone || '',
    visite.quartier || '',
    visite.superviseur || '',
    visite.gestionnaire || '',
    visite.auteur || '',
    visite.type_libelle || visite.type || '',
    visite.commentaire || '',
    visite.latitude ?? '',
    visite.longitude ?? '',
  ].map(echapperCsv).join(';'));
  // BOM UTF-8 pour qu'Excel affiche correctement les accents.
  return `\uFEFF${entetes.join(';')}\r\n${corps.join('\r\n')}`;
};

const telechargerCsv = (lignes) => {
  const contenu = construireCsv(lignes);
  const blob = new Blob([contenu], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const lien = document.createElement('a');
  const jour = new Date().toISOString().slice(0, 10);
  lien.href = url;
  lien.download = `rapports_visite_${jour}.csv`;
  document.body.appendChild(lien);
  lien.click();
  document.body.removeChild(lien);
  URL.revokeObjectURL(url);
};

// ─── Page ────────────────────────────────────────────────────────────────────
export default function RapportsVisitePage() {
  const user = useAuthStore((state) => state.user);
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  const estEncadrement = ROLES_ENCADREMENT.includes(role);

  const [recherche, setRecherche] = useState('');
  const [typeFiltre, setTypeFiltre] = useState('');
  const [superviseurFiltre, setSuperviseurFiltre] = useState('');
  const [depuisFiltre, setDepuisFiltre] = useState('');
  // Superviseurs déjà rencontrés : le select reste alimenté même quand un
  // filtre est actif (sinon il ne contiendrait plus que la valeur choisie).
  const [superviseursConnus, setSuperviseursConnus] = useState([]);

  const {
    data: stats,
    isLoading: statsLoading,
    isError: statsError,
    refetch: refetchStats,
  } = useQuery(
    'visites-pdv-statistiques',
    () => api.get('/visites-pdv/statistiques').then((reponse) => reponse.data),
    { enabled: estEncadrement, staleTime: 30000, retry: false }
  );

  const {
    data,
    isLoading,
    isError,
    error,
    refetch,
    isFetching,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
  } = useInfiniteQuery(
    ['visites-pdv-toutes', typeFiltre, superviseurFiltre, depuisFiltre],
    ({ pageParam = 0 }) => api.get('/visites-pdv/toutes', {
      params: {
        type: typeFiltre || undefined,
        superviseur: superviseurFiltre || undefined,
        depuis: depuisFiltre || undefined,
        skip: pageParam,
        limit: PAGE_SIZE,
      },
    }).then((reponse) => reponse.data),
    {
      enabled: estEncadrement,
      staleTime: 30000,
      retry: false,
      keepPreviousData: true,
      getNextPageParam: (dernierePage, toutesLesPages) => {
        const charges = toutesLesPages.reduce(
          (total, page) => total + (page?.items?.length || 0), 0
        );
        const total = dernierePage?.count || 0;
        return charges < total ? charges : undefined;
      },
    }
  );

  const visites = useMemo(
    () => (data?.pages || []).flatMap(
      (page) => (Array.isArray(page?.items) ? page.items : [])
    ),
    [data]
  );

  useEffect(() => {
    if (!visites.length) return;
    setSuperviseursConnus((precedents) => {
      const fusion = new Set(precedents);
      visites.forEach((visite) => {
        if (visite.superviseur) fusion.add(visite.superviseur);
      });
      if (fusion.size === precedents.length) return precedents;
      return Array.from(fusion).sort((a, b) => a.localeCompare(b, 'fr'));
    });
  }, [visites]);

  const visitesFiltrees = useMemo(() => {
    const q = normaliserTexte(recherche);
    if (!q) return visites;
    return visites.filter((visite) => {
      const champs = [
        visite.pdv_nom, visite.numero_pdv, visite.commentaire, visite.auteur,
        visite.zone, visite.quartier, visite.superviseur,
      ].filter(Boolean).map(normaliserTexte).join(' ');
      return champs.includes(q);
    });
  }, [visites, recherche]);

  const total = data?.pages?.[0]?.count || 0;
  const erreur = error?.response?.data?.detail || error?.message;
  const estRefus = error?.response?.status === 403;

  const kpis = [
    { key: 'total', label: 'Total visites', icon: '🗒️', color: '#4a9eff' },
    { key: 'cette_semaine', label: 'Cette semaine', icon: '📅', color: '#00d68f' },
    { key: 'nb_pdv_couverts', label: 'PDV couverts', icon: '🏪', color: '#FF6900' },
    { key: 'nb_superviseurs_actifs', label: 'Superviseurs actifs', icon: '👥', color: '#a855f7' },
  ];

  const valeurKpi = (cle) => {
    if (statsLoading) return '…';
    if (statsError) return '—';
    return stats?.[cle] ?? 0;
  };

  const actualiser = () => {
    refetch();
    refetchStats();
  };

  const rechercheActive = Boolean(recherche.trim());
  const filtresActifs = Boolean(typeFiltre || superviseurFiltre || depuisFiltre);

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">Rapports de visite terrain</h1>
          <p className="page-subtitle">
            Tous les compte rendus saisis par les superviseurs — commentaires et positions GPS.
          </p>
        </div>
        <div className="rv-actions">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={actualiser}
            disabled={!estEncadrement || isFetching || statsLoading}
          >
            <span className={isFetching ? 'rv-spin' : ''} aria-hidden="true">🔄</span> Actualiser
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => telechargerCsv(visitesFiltrees)}
            disabled={!visitesFiltrees.length}
            title="Exporter les rapports affichés au format CSV"
          >
            <span aria-hidden="true">⬇️</span> Export CSV
          </button>
        </div>
      </div>

      {!estEncadrement ? (
        <div className="card rv-state">
          <div className="rv-state-icon">🔐</div>
          <div className="rv-state-title">Accès réservé à l'encadrement</div>
          <div className="rv-state-text">
            Seuls les rôles admin, manager, RC et conformité peuvent consulter
            l'ensemble des rapports de visite.
          </div>
        </div>
      ) : isError ? (
        <div className="card rv-state">
          <div className="rv-state-icon">⚠️</div>
          <div className="rv-state-title">
            {estRefus ? 'Accès refusé' : 'Impossible de charger les rapports de visite'}
          </div>
          <div className="rv-state-text">
            {estRefus
              ? "Votre compte n'a pas les droits nécessaires pour consulter les rapports de visite."
              : (erreur || 'Une erreur est survenue, veuillez réessayer.')}
          </div>
          {!estRefus && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => refetch()}>
              <span aria-hidden="true">🔄</span> Réessayer
            </button>
          )}
        </div>
      ) : (
        <>
          {/* ── KPI cards ──────────────────────────────────────────────────── */}
          <div className="rv-kpis">
            {kpis.map((kpi) => (
              <div
                key={kpi.key}
                className="rv-kpi"
                style={{ borderLeftColor: kpi.color }}
              >
                <div className="rv-kpi-top">
                  <span className="rv-kpi-value" style={{ color: kpi.color }}>
                    {valeurKpi(kpi.key)}
                  </span>
                  <span className="rv-kpi-icon" aria-hidden="true">{kpi.icon}</span>
                </div>
                <span className="rv-kpi-label">{kpi.label}</span>
              </div>
            ))}
          </div>

          {statsError && (
            <div className="rv-inline-error">
              Les statistiques ne sont pas disponibles pour le moment.
            </div>
          )}

          {/* ── Filtres ────────────────────────────────────────────────────── */}
          <div className="rv-filters">
            <div className="rv-field rv-field-search">
              <label htmlFor="rv-recherche">Recherche</label>
              <input
                id="rv-recherche"
                type="text"
                value={recherche}
                onChange={(evenement) => setRecherche(evenement.target.value)}
                placeholder="PDV, commentaire, auteur…"
              />
            </div>
            <div className="rv-field">
              <label htmlFor="rv-type">Type</label>
              <select
                id="rv-type"
                value={typeFiltre}
                onChange={(evenement) => setTypeFiltre(evenement.target.value)}
              >
                {TYPES.map((type) => (
                  <option key={type.value || 'tous'} value={type.value}>
                    {type.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="rv-field">
              <label htmlFor="rv-superviseur">Superviseur</label>
              <select
                id="rv-superviseur"
                value={superviseurFiltre}
                onChange={(evenement) => setSuperviseurFiltre(evenement.target.value)}
              >
                <option value="">Tous les superviseurs</option>
                {superviseursConnus.map((nom) => (
                  <option key={nom} value={nom}>{nom}</option>
                ))}
              </select>
            </div>
            <div className="rv-field">
              <label htmlFor="rv-depuis">Depuis le</label>
              <input
                id="rv-depuis"
                type="date"
                value={depuisFiltre}
                onChange={(evenement) => setDepuisFiltre(evenement.target.value)}
              />
            </div>
          </div>

          {/* ── Tableau ────────────────────────────────────────────────────── */}
          {isLoading ? (
            <div className="card rv-state">
              <div className="rv-state-icon">⏳</div>
              <div className="rv-state-title">Chargement des rapports…</div>
              <div className="rv-state-text">Récupération des visites terrain.</div>
            </div>
          ) : visitesFiltrees.length === 0 ? (
            <div className="card rv-state">
              <div className="rv-state-icon">📭</div>
              <div className="rv-state-title">Aucun rapport de visite</div>
              <div className="rv-state-text">
                {rechercheActive || filtresActifs
                  ? 'Aucun rapport ne correspond aux filtres sélectionnés.'
                  : 'Aucun rapport de visite n’a encore été saisi par les superviseurs.'}
              </div>
            </div>
          ) : (
            <div className="rv-table-wrap">
              <table className="rv-table">
                <thead>
                  <tr>
                    <th>Date / heure</th>
                    <th>PDV</th>
                    <th>Zone / Quartier</th>
                    <th>Superviseur</th>
                    <th>Auteur</th>
                    <th>Type</th>
                    <th>Commentaire</th>
                    <th>GPS</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {visitesFiltrees.map((visite) => {
                    const style = TYPE_STYLES[visite.type] || TYPE_STYLES.AUTRE;
                    const latitude = coordonnee(visite.latitude);
                    const longitude = coordonnee(visite.longitude);
                    const aGps = latitude !== null && longitude !== null;
                    return (
                      <tr key={visite.id}>
                        <td className="rv-nowrap">{formatDate(visite.created_at)}</td>
                        <td>
                          <div className="rv-pdv-nom">{visite.pdv_nom || '—'}</div>
                          <div className="rv-muted">n° {visite.numero_pdv || '—'}</div>
                        </td>
                        <td>
                          <div>{visite.zone || '—'}</div>
                          <div className="rv-muted">{visite.quartier || '—'}</div>
                        </td>
                        <td>{visite.superviseur || '—'}</td>
                        <td>
                          <div>{visite.auteur || '—'}</div>
                          <div className="rv-muted">{roleLabel(visite.role_auteur)}</div>
                        </td>
                        <td>
                          <span
                            className="rv-badge"
                            style={{ background: style.bg, color: style.color }}
                          >
                            {visite.type_libelle || visite.type || 'Autre'}
                          </span>
                        </td>
                        <td>
                          <div
                            className="rv-commentaire"
                            title={visite.commentaire || ''}
                          >
                            {visite.commentaire || '—'}
                          </div>
                        </td>
                        <td className="rv-nowrap">
                          {aGps ? (
                            <div className="rv-gps">
                              <span className="rv-gps-coords">{latitude}, {longitude}</span>
                              <a
                                className="rv-link"
                                href={`https://www.google.com/maps?q=${visite.latitude},${visite.longitude}`}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                📍 Ouvrir la carte
                              </a>
                            </div>
                          ) : '—'}
                        </td>
                        <td className="rv-nowrap">
                          <Link className="rv-link" to={`/pdvs/${visite.pdv_id}`}>
                            🏪 Fiche PDV
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* ── Pagination « Charger plus » ────────────────────────────────── */}
          {!isLoading && visitesFiltrees.length > 0 && (
            <div className="rv-footer">
              <span className="rv-muted">
                {visitesFiltrees.length} rapport{visitesFiltrees.length > 1 ? 's' : ''} affiché
                {visitesFiltrees.length > 1 ? 's' : ''} sur {total}
              </span>
              {hasNextPage && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => fetchNextPage()}
                  disabled={isFetchingNextPage}
                >
                  {isFetchingNextPage ? 'Chargement…' : 'Charger plus'}
                </button>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
