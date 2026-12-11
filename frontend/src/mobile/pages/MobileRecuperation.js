import React, { useMemo, useState } from 'react';
import { useQuery } from 'react-query';
import { Link } from 'react-router-dom';
import api from '../../services/api';
import { fmtN, fmtCourt, fmtPct, couleurVariation, libellePriorite, classePriorite } from '../format';
import { Hero, Kpi, Bloc } from '../ui';
import RapportVisite from '../components/RapportVisite';
import useAuthStore from '../../store/authStore';

const PRIO_FILTRES = [
  { id: 'TOUS', label: 'Tous' },
  { id: 'P1', label: 'P1 · Urgent' },
  { id: 'P2', label: 'P2 · Élevée' },
  { id: 'P3', label: 'P3 · Moyenne' },
  { id: 'P4', label: 'P4 · Faible' },
];

const METRIQUES = [
  { id: 'volume', label: 'Volume' },
  { id: 'real', label: 'Gain réel' },
];

/**
 * « PDV à récupérer » — PDV de mon réseau dont l'activité baisse.
 * Le classement vient de l'analyse de performance (score de risque /100 sur 4 critères :
 * intensité de la baisse, persistance, baisse récente, impact financier).
 * Le backend restreint automatiquement aux PDV de l'utilisateur connecté.
 */
export default function MobileRecuperation() {
  const user = useAuthStore(st => st.user);
  const estGestionnaire = (user?.role || '').toLowerCase().replace('userrole.', '') === 'gestionnaire';
  const [mode, setMode] = useState('hebdo');
  const [metrique, setMetrique] = useState('volume');
  const [prio, setPrio] = useState('TOUS');
  const [ouvert, setOuvert] = useState(null);
  // PDV dont on saisit le rapport de visite (overlay plein écran).
  const [rapport, setRapport] = useState(null);

  const { data, isLoading, isError } = useQuery(
    ['m-recup', mode, metrique],
    () => api.get('/analyse-perf/recuperation', { params: { mode, metrique } }).then(r => r.data),
    { staleTime: 120000 }
  );

  const k = data?.kpis || {};
  const liste = useMemo(() => {
    const arr = data?.pdvs || [];
    const filtres = prio === 'TOUS' ? arr : arr.filter(p => p.priorite === prio);
    // Gestionnaire : regroupé par superviseur (son périmètre uniquement)
    if (estGestionnaire) {
      return [...filtres].sort((a, b) => (a.superviseur || '').localeCompare(b.superviseur || ''));
    }
    return filtres;
  }, [data, prio, estGestionnaire]);

  // Synthèse par superviseur (gestionnaire)
  const parSuperviseur = useMemo(() => {
    if (!estGestionnaire) return [];
    const m = new Map();
    (data?.pdvs || []).forEach(p => {
      const cle = p.superviseur || 'Sans superviseur';
      const g = m.get(cle) || { nom: cle, nb: 0, perte: 0, urgents: 0 };
      g.nb += 1;
      g.perte += Number(p.perte_valeur) || 0;
      if ((p.priorite || '') === 'P1') g.urgents += 1;
      m.set(cle, g);
    });
    return [...m.values()].sort((a, b) => b.perte - a.perte);
  }, [data, estGestionnaire]);

  const unite = metrique === 'volume' ? 'F' : 'F';
  const libelleMetrique = metrique === 'volume' ? 'Volume' : 'Gain réel';

  return (
    <div>
      <Hero
        titre="En urgence"
        role="PDV à récupérer · Mon réseau"
        sousTitre={data ? `${fmtN(k.nb_pdv_analyses || 0)} PDV analysés` : undefined}
      />

      <div className="m-toggle">
        <button className={mode === 'hebdo' ? 'active' : ''} onClick={() => setMode('hebdo')}>🗓️ Semaine</button>
        <button className={mode === 'mensuel' ? 'active' : ''} onClick={() => setMode('mensuel')}>📅 Mois</button>
      </div>

      <div className="m-chips">
        {METRIQUES.map(m => (
          <button key={m.id} className={'m-chip' + (metrique === m.id ? ' active' : '')} onClick={() => setMetrique(m.id)}>
            {m.label}
          </button>
        ))}
      </div>

      <div className="m-kpi-grid" style={{ marginBottom: 12 }}>
        <Kpi icone="📉" label="PDV en baisse" valeur={fmtN(k.nb_baisse)} sub={libelleMetrique} couleur="#4a9eff" />
        <Kpi icone="💸" label="Perte de valeur" valeur={fmtCourt(k.perte_totale)} sub={`${unite} · récupérable`} couleur="#ff4757" />
        <Kpi icone="🔴" label="Urgents (P1)" valeur={fmtN(k.nb_p1)} sub="score le plus élevé" couleur="#ff4757" />
        <Kpi icone="🟠" label="Élevés (P2)" valeur={fmtN(k.nb_p2)} sub="à traiter ensuite" couleur="#ffa502" />
      </div>

      <div className="m-chips">
        {PRIO_FILTRES.map(p => (
          <button key={p.id} className={'m-chip' + (prio === p.id ? ' active' : '')} onClick={() => setPrio(p.id)}>
            {p.label}
          </button>
        ))}
      </div>

      {estGestionnaire && parSuperviseur.length > 0 && (
        <Bloc titre="Par superviseur" sousTitre="Touchez un superviseur pour voir ses PDV à problème">
          {parSuperviseur.map(g => {
            const ses = liste.filter(p => (p.superviseur || 'Sans superviseur') === g.nom);
            const ouvertIci = ouvert === g.nom;
            return (
              <div key={g.nom} style={{ borderBottom: '1px solid var(--fm-border)', padding: '6px 0' }}>
                <button onClick={() => setOuvert(ouvertIci ? null : g.nom)}
                  style={{ display: 'flex', alignItems: 'center', gap: 10, width: '100%', background: 'transparent',
                    border: 'none', padding: '8px 0', textAlign: 'left', cursor: 'pointer', fontFamily: 'inherit' }}>
                  <div style={{ width: 34, height: 34, borderRadius: 10, flexShrink: 0, display: 'flex', alignItems: 'center',
                    justifyContent: 'center', background: 'rgba(255,105,0,0.15)', border: '1px solid rgba(255,105,0,0.35)', fontSize: 15 }}>👤</div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontSize: 13.5, fontWeight: 800, color: '#fff' }}>{g.nom}</div>
                    <div style={{ fontSize: 11, color: 'var(--fm-muted)' }}>
                      {fmtN(g.nb)} PDV en difficulté · {fmtN(g.urgents)} urgent(s) P1
                    </div>
                  </div>
                  <div style={{ textAlign: 'right', flexShrink: 0 }}>
                    <div style={{ fontSize: 12.5, fontWeight: 900, color: '#ff8b96' }}>{fmtCourt(g.perte)}</div>
                    <div style={{ fontSize: 10.5, color: 'var(--fm-muted)' }}>perte</div>
                  </div>
                  <span style={{ color: 'var(--fm-muted)', fontSize: 18, marginLeft: 4 }}>{ouvertIci ? '▾' : '›'}</span>
                </button>

                {ouvertIci && (
                  <div style={{ paddingLeft: 6, paddingBottom: 6 }}>
                    {ses.map(p => (
                      <div key={p.pdv_id} className="m-item" style={{ marginTop: 8 }}>
                        <div className="m-item-top">
                          <div className="m-item-title" style={{ fontSize: 13.5 }}>{p.nom || `PDV ${p.numero_pdv}`}</div>
                          <span className={'m-badge ' + classePriorite(p.priorite)}>{libellePriorite(p.priorite)}</span>
                        </div>
                        <div className="m-item-sub">
                          N° {p.numero_pdv}
                          {p.zone ? ` · ${p.zone}` : ''}{p.quartier ? ` · ${p.quartier}` : ''}
                        </div>
                        <div style={{ marginTop: 8, fontSize: 12, color: 'var(--fm-text)', lineHeight: 1.55 }}>
                          <div>📉 <b>Baisse</b> : {fmtPct(p.var_recente)} sur la période récente, sur <b>{fmtN(p.nb_baisses)}</b> période(s).</div>
                          <div>💸 <b>Perte estimée</b> : <b style={{ color: '#ff8b96' }}>{fmtCourt(p.perte_valeur)}</b> de valeur non réalisée.</div>
                          <div>⚠️ <b>Score de risque</b> : {fmtN(p.score)} / 100
                            {p.priorite ? ` — priorité ${libellePriorite(p.priorite)}` : ''}.</div>
                        </div>
                        <div className="m-progress" style={{ marginTop: 8 }}>
                          <i style={{ width: `${Math.max(0, Math.min(100, Number(p.score) || 0))}%` }} />
                        </div>
                        <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
                          <Link to={`/m/pdv/${p.pdv_id}`} className="m-btn secondary" style={{ flex: 1, padding: 9, fontSize: 12.5 }}>
                            🏪 Voir la fiche du PDV
                          </Link>
                          <button type="button" className="m-btn" style={{ flex: 1, padding: 9, fontSize: 12.5, width: 'auto' }}
                            onClick={() => setRapport(p)}>
                            📝 Rapport de visite
                          </button>
                          {p.telephone && <a className="m-btn" href={`tel:${p.telephone}`} style={{ padding: 9, width: 50 }}>📞</a>}
                        </div>
                      </div>
                    ))}
                    {ses.length === 0 && <div className="m-empty">Aucun PDV à problème pour ce superviseur.</div>}
                  </div>
                )}
              </div>
            );
          })}
        </Bloc>
      )}

      {isLoading && <div className="m-empty">Analyse en cours…</div>}
      {isError && <div className="m-empty">Impossible de charger l'analyse.<br />Vérifiez votre connexion.</div>}
      {!isLoading && !isError && liste.length === 0 && (
        <div className="m-empty">
          Aucun PDV de votre réseau n'est en baisse sur cette période. 👍
        </div>
      )}

      {!estGestionnaire && liste.slice(0, 200).map(p => (
        <div key={p.pdv_id} className="m-item">
          <Link to={`/m/pdv/${p.pdv_id}`} style={{ display: 'block', color: 'inherit', textDecoration: 'none' }}>
            <div className="m-item-top">
              <div className="m-item-title">{p.nom || `PDV ${p.numero_pdv}`}</div>
              <span className={'m-badge ' + classePriorite(p.priorite)}>{libellePriorite(p.priorite)}</span>
            </div>
            <div className="m-item-sub">
              N° {p.numero_pdv}
              {p.quartier ? ` · ${p.quartier}` : ''}
              {p.zone ? ` · ${p.zone}` : ''}
              {p.superviseur ? ` · Sup. ${p.superviseur}` : ''}
            </div>
            <div className="m-item-metrics">
              <div>Score risque<b>{fmtN(p.score)} / 100</b></div>
              <div>Perte<b>{fmtCourt(p.perte_valeur)}</b></div>
              <div>Baisse récente<b style={{ color: couleurVariation(p.var_recente) }}>{fmtPct(p.var_recente)}</b></div>
              <div>Périodes en baisse<b>{fmtN(p.nb_baisses)}</b></div>
            </div>
            <div className="m-progress">
              <i style={{ width: `${Math.max(0, Math.min(100, Number(p.score) || 0))}%` }} />
            </div>
          </Link>
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <Link to={`/m/pdv/${p.pdv_id}`} className="m-btn secondary" style={{ flex: 1, padding: 9, fontSize: 12.5 }}>
              🏪 Voir la fiche
            </Link>
            <button type="button" className="m-btn" style={{ flex: 1, padding: 9, fontSize: 12.5, width: 'auto' }}
              onClick={() => setRapport(p)}>
              📝 Rapport de visite
            </button>
          </div>
        </div>
      ))}

      {rapport && <RapportVisite pdv={rapport} type="URGENCE" onClose={() => setRapport(null)} />}

      {!estGestionnaire && liste.length > 200 && (
        <div className="m-empty">200 PDV affichés sur {fmtN(liste.length)}. Affinez avec les filtres.</div>
      )}
    </div>
  );
}
