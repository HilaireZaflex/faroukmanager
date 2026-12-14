import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from 'react-query';
import { useNavigate } from 'react-router-dom';
import { Search, Download, Plus, Store, ChevronRight, X } from 'lucide-react';
import * as XLSX from 'xlsx';
import api from '../services/api';
import toast from 'react-hot-toast';
import useAuthStore from '../store/authStore';
import { useLocalites, avecValeur } from '../components/common/localites';
import './PDVsPage.css';

const TYPE_CONFIG = {
  RS: { label: 'RS', className: 'badge-info' },
  RSF: { label: 'RSF', className: 'badge-orange' },
  RNS: { label: 'RNS', className: 'badge-neutral' },
  KIOSQUE: { label: 'Kiosque', className: 'badge-warning' },
};

const MEDAILLE = { OR: '🥇', ARGENT: '🥈', BRONZE: '🥉', AUCUNE: '' };

// Nettoyer les valeurs "nan" (venant d'imports pandas) → afficher "—"
const clean = (val) => (!val || val === 'nan' || val === 'NaN' || val === 'None') ? null : val;

function HealthBar({ score }) {
  const color = score >= 70 ? '#00d68f' : score >= 40 ? '#ffa502' : '#ff4757';
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
      <div className="progress-bar" style={{ width: 80 }}>
        <div className="progress-fill" style={{ width: `${score}%`, background: color }} />
      </div>
      <span style={{ fontSize: 12, fontWeight: 600, color }}>{score?.toFixed(0)}</span>
    </div>
  );
}

const INITIAL_FORM = {
  // Infos gérant
  prenom: '', nom: '', numero_pdv: '', numero_personnel: '',
  date_naissance: '', nationalite: '', type_piece: '', date_delivrance: '', numero_piece: '',
  domicile: '', telephone: '',
  // Infos PDV
  type_activite: '', adresse_pdv: '', type_pdv: 'RS', date_activation: '',
  montant_activation: '',
  // Réseau
  zone: '', sous_zone: '', quartier: '',
  nom_garant: '', tel_garant: '',
  developpeur: '', tel_developpeur: '',
  gestionnaire: '', tel_gestionnaire: '',
  superviseur: '', tel_superviseur: '',
  teleconseillere: '', tel_teleconseillere: '',
  // Formations suivies
  kaabu: false, nafama: false, omy: false, lbft: false,
  statut: 'ACTIF',
};

// Composants UI réutilisables
const FL = ({ label, required, children }) => (
  <div style={{ marginBottom: 4 }}>
    <label style={{ fontSize: 10, color: '#FF6900', display:'block', marginBottom: 3, fontWeight: 700, textTransform:'uppercase', letterSpacing:'0.5px' }}>
      {label}{required && <span style={{ color:'#ff4757' }}> *</span>}
    </label>
    {children}
  </div>
);
const FI = ({ placeholder, value, onChange, type='text', required }) => (
  <input type={type} placeholder={placeholder} value={value} onChange={onChange} required={required}
    style={{ width:'100%', padding:'8px 12px', borderRadius:8, border:'1px solid rgba(255,255,255,0.1)',
      background:'rgba(255,255,255,0.05)', color:'#fff', fontSize:13, outline:'none',
      boxSizing:'border-box' }} />
);
const FS = ({ value, onChange, children }) => (
  <select value={value} onChange={onChange}
    style={{ width:'100%', padding:'8px 12px', borderRadius:8, border:'1px solid rgba(255,255,255,0.1)',
      background:'rgba(20,20,35,0.9)', color:'#fff', fontSize:13 }}>
    {children}
  </select>
);
const Section = ({ title, icon, children, cols=2 }) => (
  <div style={{ marginBottom: 20 }}>
    <div style={{ display:'flex', alignItems:'center', gap:8, marginBottom:12, paddingBottom:8, borderBottom:'1px solid rgba(255,105,0,0.2)' }}>
      <span style={{ fontSize:16 }}>{icon}</span>
      <span style={{ fontSize:12, fontWeight:800, color:'#FF6900', textTransform:'uppercase', letterSpacing:'1px' }}>{title}</span>
    </div>
    <div style={{ display:'grid', gridTemplateColumns:`repeat(${cols}, 1fr)`, gap:10 }}>
      {children}
    </div>
  </div>
);

function NouveauPDVModal({ onClose, onSuccess, zones }) {
  const [form, setForm] = useState(INITIAL_FORM);
  const [loading, setLoading] = useState(false);
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

  // Référentiel géographique (Paramètres → Zones & Localités)
  const { zones: zonesRef, sousZones, quartiers } = useLocalites();
  const zoneOptions = Array.from(new Set([...(zones || []), ...zonesRef]))
    .sort((a, b) => String(a).localeCompare(String(b)));

  // Charger l'équipe réseau depuis le backend
  const { data: equipe } = useQuery('equipe-reseau',
    () => api.get('/reseau/equipe').then(r => r.data).catch(() => ({ superviseurs:[], gestionnaires:[], developpeurs:[], teleconseilleres:[] })),
    { staleTime: 300000 }
  );

  // Sélecteur avec auto-remplissage du téléphone
  const TeamSelect = ({ label, nameKey, telKey, options=[] }) => (
    <FL label={label}>
      <FS value={form[nameKey]} onChange={e => {
        const nom = e.target.value;
        const found = options.find(o => o.nom === nom);
        setForm(f => ({ ...f, [nameKey]: nom, [telKey]: found?.telephone || '' }));
      }}>
        <option value="">-- Sélectionner --</option>
        {options.map(o => <option key={o.nom} value={o.nom}>{o.nom}</option>)}
      </FS>
    </FL>
  );

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.numero_pdv || !form.zone) {
      toast.error('Numéro PDV et Zone sont obligatoires');
      return;
    }
    setLoading(true);
    try {
      const payload = {
        numero_pdv: form.numero_pdv,
        nom: `${form.prenom} ${form.nom}`.trim() || form.numero_pdv,
        numero_personnel: form.numero_personnel,
        type_pdv: form.type_pdv || 'RS',
        zone: form.zone,
        sous_zone: form.sous_zone,
        quartier: form.quartier,
        adresse: form.adresse_pdv,
        telephone: form.telephone,
        nom_gerant: `${form.prenom} ${form.nom}`.trim(),
        superviseur: form.superviseur,
        gestionnaire: form.gestionnaire,
        developpeur: form.developpeur,
        teleconseillere: form.teleconseillere,
        statut: 'ACTIF',
        nouvelle_creation: true,
        date_activation: form.date_activation || null,
      };
      await api.post('/pdvs', payload);
      toast.success(`PDV "${payload.nom}" créé avec succès !`);
      onSuccess();
      onClose();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Erreur lors de la création');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div onClick={e => e.stopPropagation()} style={{
        background: 'linear-gradient(135deg, #0f0f1e 0%, #1a1a2e 100%)',
        border: '1px solid rgba(255,105,0,0.3)',
        borderRadius: 16, width: '95%', maxWidth: 780,
        maxHeight: '92vh', overflowY: 'auto',
        padding: '28px 32px', position: 'relative',
        boxShadow: '0 25px 60px rgba(0,0,0,0.6)',
      }}>
        {/* Header */}
        <div style={{ display:'flex', justifyContent:'space-between', alignItems:'center', marginBottom:24 }}>
          <div style={{ display:'flex', alignItems:'center', gap:12 }}>
            <div style={{ width:42, height:42, borderRadius:12, background:'linear-gradient(135deg,#FF6900,#ff9500)', display:'flex', alignItems:'center', justifyContent:'center', fontSize:20 }}>📋</div>
            <div>
              <div style={{ fontSize:17, fontWeight:800, color:'#fff' }}>FICHE DE RENSEIGNEMENTS</div>
              <div style={{ fontSize:11, color:'#FF6900', fontWeight:600, letterSpacing:'1px' }}>FAROUK DISTRIBUTION — NOUVELLE ACTIVATION</div>
            </div>
          </div>
          <button onClick={onClose} style={{ background:'rgba(255,255,255,0.06)', border:'1px solid rgba(255,255,255,0.1)', borderRadius:8, color:'#aaa', padding:'6px 10px', cursor:'pointer', fontSize:16 }}>✕</button>
        </div>

        <form onSubmit={handleSubmit}>

          {/* SECTION 1 — Informations Gérant */}
          <Section title="Informations du Gérant" icon="👤" cols={3}>
            <FL label="Prénom"><FI placeholder="Prénom" value={form.prenom} onChange={e=>set('prenom',e.target.value)} /></FL>
            <FL label="Nom"><FI placeholder="Nom" value={form.nom} onChange={e=>set('nom',e.target.value)} /></FL>
            <FL label="Nationalité"><FI placeholder="Nationalité" value={form.nationalite} onChange={e=>set('nationalite',e.target.value)} /></FL>
            <FL label="Date de naissance"><FI type="date" value={form.date_naissance} onChange={e=>set('date_naissance',e.target.value)} /></FL>
            <FL label="Type de pièce">
              <FS value={form.type_piece} onChange={e=>set('type_piece',e.target.value)}>
                <option value="">Sélectionner</option>
                <option value="CNI">CNI</option>
                <option value="Passeport">Passeport</option>
                <option value="Permis">Permis de conduire</option>
                <option value="Autre">Autre</option>
              </FS>
            </FL>
            <FL label="Numéro de pièce"><FI placeholder="N° pièce d'identité" value={form.numero_piece} onChange={e=>set('numero_piece',e.target.value)} /></FL>
            <FL label="Date de délivrance"><FI type="date" value={form.date_delivrance} onChange={e=>set('date_delivrance',e.target.value)} /></FL>
            <FL label="Domicile"><FI placeholder="Adresse domicile" value={form.domicile} onChange={e=>set('domicile',e.target.value)} /></FL>
          </Section>

          {/* SECTION 2 — Informations PDV */}
          <Section title="Informations du PDV" icon="🏪" cols={3}>
            <FL label="Numéro Flotte *" required><FI placeholder="N° Flotte" value={form.numero_pdv} onChange={e=>set('numero_pdv',e.target.value)} required /></FL>
            <FL label="N° Personnel"><FI placeholder="N° Personnel" value={form.numero_personnel} onChange={e=>set('numero_personnel',e.target.value)} /></FL>
            <FL label="Type de réseau">
              <FS value={form.type_pdv} onChange={e=>set('type_pdv',e.target.value)}>
                <option value="RS">RS (Revendeur Spécial)</option>
                <option value="RSF">RSF</option>
                <option value="RNS">RNS</option>
                <option value="KIOSQUE">Kiosque</option>
                <option value="DEALER">Dealer</option>
              </FS>
            </FL>
            <FL label="Type d'activité"><FI placeholder="Ex: Commerce, Boutique..." value={form.type_activite} onChange={e=>set('type_activite',e.target.value)} /></FL>
            <FL label="Zone *" required>
              <FS value={form.zone} onChange={e=>set('zone',e.target.value)} required>
                <option value="">Sélectionner une zone</option>
                {avecValeur(zoneOptions, form.zone).map(z => <option key={z} value={z}>{z}</option>)}
              </FS>
            </FL>
            <FL label="Sous-zone">
              <FS value={form.sous_zone} onChange={e=>set('sous_zone',e.target.value)}>
                <option value="">Sélectionner une sous-zone</option>
                {avecValeur(sousZones, form.sous_zone).map(sz => <option key={sz} value={sz}>{sz}</option>)}
              </FS>
            </FL>
            <FL label="Quartier / Localité">
              <FS value={form.quartier} onChange={e=>set('quartier',e.target.value)}>
                <option value="">Sélectionner un quartier</option>
                {avecValeur(quartiers, form.quartier).map(q => <option key={q} value={q}>{q}</option>)}
              </FS>
            </FL>
            <FL label="Adresse PDV" required><FI placeholder="Adresse complète du PDV" value={form.adresse_pdv} onChange={e=>set('adresse_pdv',e.target.value)} /></FL>
            <FL label="Date d'activation"><FI type="date" value={form.date_activation} onChange={e=>set('date_activation',e.target.value)} /></FL>
            <FL label="Montant d'activation (FCFA)"><FI type="number" placeholder="0" value={form.montant_activation} onChange={e=>set('montant_activation',e.target.value)} /></FL>
          </Section>

          {/* SECTION 3 — Le Garant */}
          <Section title="Le Garant" icon="🤝" cols={2}>
            <FL label="Nom du Garant"><FI placeholder="Nom complet du garant" value={form.nom_garant} onChange={e=>set('nom_garant',e.target.value)} /></FL>
            <FL label="Téléphone du Garant"><FI placeholder="+223 XX XX XX XX" value={form.tel_garant} onChange={e=>set('tel_garant',e.target.value)} /></FL>
          </Section>

          {/* SECTION 4 — Équipe Réseau */}
          <Section title="Équipe Réseau" icon="👥" cols={2}>
            <TeamSelect label="Développeur" nameKey="developpeur" telKey="tel_developpeur" options={equipe?.developpeurs || []} />
            <FL label="Tél. Développeur">
              <FI placeholder="Auto-rempli ou saisir" value={form.tel_developpeur} onChange={e=>set('tel_developpeur',e.target.value)} />
            </FL>
            <TeamSelect label="Gestionnaire" nameKey="gestionnaire" telKey="tel_gestionnaire" options={equipe?.gestionnaires || []} />
            <FL label="Tél. Gestionnaire">
              <FI placeholder="Auto-rempli ou saisir" value={form.tel_gestionnaire} onChange={e=>set('tel_gestionnaire',e.target.value)} />
            </FL>
            <TeamSelect label="Superviseur" nameKey="superviseur" telKey="tel_superviseur" options={equipe?.superviseurs || []} />
            <FL label="Tél. Superviseur">
              <FI placeholder="Auto-rempli ou saisir" value={form.tel_superviseur} onChange={e=>set('tel_superviseur',e.target.value)} />
            </FL>
            <TeamSelect label="Téléconseillère" nameKey="teleconseillere" telKey="tel_teleconseillere" options={equipe?.teleconseilleres || []} />
            <FL label="Tél. Téléconseillère">
              <FI placeholder="Auto-rempli ou saisir" value={form.tel_teleconseillere} onChange={e=>set('tel_teleconseillere',e.target.value)} />
            </FL>
          </Section>

          {/* SECTION 4 — Formations suivies */}
          <div style={{ marginBottom: 20 }}>
            <div style={{ display:'flex', alignItems:'center', gap:8, marginBottom:12, paddingBottom:8, borderBottom:'1px solid rgba(255,105,0,0.2)' }}>
              <span style={{ fontSize:16 }}>🎓</span>
              <span style={{ fontSize:12, fontWeight:800, color:'#FF6900', textTransform:'uppercase', letterSpacing:'1px' }}>Formations Suivies</span>
            </div>
            <div style={{ display:'flex', gap:12, flexWrap:'wrap' }}>
              {[
                { key:'kaabu',     label:'KAABU',       color:'#00d68f', desc:'Formation Kaabu' },
                { key:'nafama',    label:'NAFAMA',       color:'#a29bfe', desc:'Formation Nafama' },
                { key:'omy',       label:'OMY/ARNAQUE',  color:'#FF6900', desc:'Formation OMY & Arnaque' },
                { key:'lbft',      label:'LBFT',         color:'#fd79a8', desc:'Formation LBFT' },
              ].map(s => (
                <div key={s.key} onClick={() => set(s.key, !form[s.key])}
                  style={{ display:'flex', alignItems:'center', gap:10, padding:'12px 20px', borderRadius:10, cursor:'pointer',
                    border: `2px solid ${form[s.key] ? s.color : 'rgba(255,255,255,0.08)'}`,
                    background: form[s.key] ? `${s.color}20` : 'rgba(255,255,255,0.03)',
                    transition:'all 0.2s', userSelect:'none' }}>
                  <div style={{ width:20, height:20, borderRadius:6, border:`2px solid ${s.color}`,
                    background: form[s.key] ? s.color : 'transparent', display:'flex', alignItems:'center', justifyContent:'center' }}>
                    {form[s.key] && <span style={{ color:'#fff', fontSize:12, fontWeight:800 }}>✓</span>}
                  </div>
                  <div>
                    <div style={{ fontSize:13, fontWeight:800, color: form[s.key] ? s.color : '#aaa' }}>{s.label}</div>
                    <div style={{ fontSize:10, color:'#666' }}>{s.desc}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Boutons */}
          <div style={{ display:'flex', gap:10, justifyContent:'flex-end', paddingTop:16, borderTop:'1px solid rgba(255,255,255,0.06)' }}>
            <button type="button" onClick={onClose}
              style={{ padding:'10px 24px', borderRadius:10, border:'1px solid rgba(255,255,255,0.1)', background:'rgba(255,255,255,0.05)', color:'#aaa', fontSize:13, cursor:'pointer', fontWeight:600 }}>
              Annuler
            </button>
            <button type="submit" disabled={loading}
              style={{ padding:'10px 28px', borderRadius:10, border:'none', background:'linear-gradient(135deg,#FF6900,#ff9500)', color:'#fff', fontSize:13, cursor:'pointer', fontWeight:700, opacity: loading ? 0.7 : 1 }}>
              {loading ? '⏳ Création...' : '✅ Créer le PDV'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function PDVsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  // Détection téléconseillère
  const user = useAuthStore(s => s.user);
  const isTelec = (user?.role || '').toLowerCase().replace('userrole.', '') === 'teleconseillere';
  // Utiliser le NOM seul pour le filtre (format PDV: "PRENOM NOM", ex: "KADIATOU DIA" → filtre par "DIA")
  const teleNom = isTelec ? (user?.nom || '').trim() : null;
  const teleName = teleNom; // alias pour params

  const [periodeType, setPeriodeType] = useState('mensuel');
  const [selectedMois, setSelectedMois] = useState(null);
  const [selectedSemaine, setSelectedSemaine] = useState(null);
  const [search, setSearch] = useState('');
  const [zone, setZone] = useState('');
  const [statut, setStatut] = useState('');
  const [quartier, setQuartier] = useState('');
  const [typePdv, setTypePdv] = useState('');
  const [nouvelleActivation, setNouvelleActivation] = useState(false);
  const [inactifPerf, setInactifPerf] = useState(false);
  const [periodeAct, setPeriodeAct] = useState('tout');
  const [dateDebutAct, setDateDebutAct] = useState('');
  const [dateFinAct, setDateFinAct] = useState('');
  const [service, setService] = useState('OMY');
  const [page, setPage] = useState(0);
  const [showModal, setShowModal] = useState(false);
  const limit = 20;

  const params = { limit, skip: page * limit };
  if (search) params.search = search;
  if (zone) params.zone = zone;
  if (statut) params.statut = statut;
  if (quartier) params.quartier = quartier;
  if (typePdv) params.type_pdv = typePdv;
  if (nouvelleActivation) params.nouvelle_activation = true;
  if (inactifPerf) params.inactif_performance = true;

  // Calcul des dates de filtre pour ACTIVATIONS
  const getActDates = () => {
    const now = new Date();
    const fmt = d => d.toISOString().slice(0, 10);
    if (periodeAct === 'aujourd_hui') {
      return { date_debut: fmt(now), date_fin: fmt(now) };
    } else if (periodeAct === 'cette_semaine') {
      const d = new Date(now); d.setDate(d.getDate() - d.getDay() + 1);
      return { date_debut: fmt(d), date_fin: fmt(now) };
    } else if (periodeAct === 'ce_mois') {
      return { date_debut: `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-01`, date_fin: fmt(now) };
    } else if (periodeAct === 'custom') {
      const r = {};
      if (dateDebutAct) r.date_debut = dateDebutAct;
      if (dateFinAct) r.date_fin = dateFinAct;
      return r;
    }
    return {};
  };
  if (nouvelleActivation) Object.assign(params, getActDates());
  // Téléconseillère : filtrer uniquement ses PDVs
  if (isTelec && teleName) params.teleconseillere = teleName;

  const { data: pdvs = [], isLoading } = useQuery(
    ['pdvs', params],
    () => api.get('/pdvs', { params }).then(r => r.data),
    { keepPreviousData: true, staleTime: 300000 }
  );

  const { data: lastAvailable } = useQuery('last-available', () => api.get('/dashboard/last-available').then(r => r.data), { staleTime: 300000 });
  const mois = selectedMois || lastAvailable?.last_month?.mois || new Date().getMonth() + 1;
  const annee = lastAvailable?.last_month?.annee || new Date().getFullYear();
  const lastSemaine = selectedSemaine || lastAvailable?.last_week?.semaine;
  const lastSemaineAnnee = lastAvailable?.last_week?.annee;
  const MOIS_NOMS = ['Jan','Fév','Mar','Avr','Mai','Jun','Jul','Aoû','Sep','Oct','Nov','Déc'];
  const moisDisponibles = lastAvailable?.mois_disponibles || [];
  const semainesDisponibles = lastAvailable?.semaines_disponibles || [];
  
  const { data: statsBase } = useQuery('pdv-stats', () => api.get('/pdvs/stats').then(r => r.data), { staleTime: 300000 });
  const { data: dashboardMonthly } = useQuery(['pdv-dashboard-monthly', annee, mois, zone, typePdv, service], () =>
    api.get('/dashboard/monthly', { params: { annee, mois, ...(zone ? { zone } : {}), ...(typePdv ? { type_pdv: typePdv } : {}), service } }).then(r => r.data),
    { staleTime: 0, enabled: periodeType === 'mensuel' && !!lastAvailable && service !== 'NAFAMA' });
  const { data: dashboardWeekly } = useQuery(['pdv-dashboard-weekly', lastSemaineAnnee, lastSemaine, zone, typePdv, service], () =>
    api.get('/dashboard/weekly', { params: { annee: lastSemaineAnnee, semaine: lastSemaine, ...(zone ? { zone } : {}), ...(typePdv ? { type_pdv: typePdv } : {}), service } }).then(r => r.data),
    { staleTime: 0, enabled: periodeType === 'hebdo' && !!lastAvailable && !!lastSemaine && service !== 'NAFAMA' });

  // NAFAMA : données depuis nos endpoints dédiés
  const { data: nafamaPeriods } = useQuery(
    'nafama-periods-pdv',
    () => api.get('/nafama/periods').then(r => r.data),
    { staleTime: 300000, enabled: service === 'NAFAMA' }
  );
  const nafamaMois = nafamaPeriods?.mois || [];
  const nafamaLastMois = nafamaMois.length ? nafamaMois[nafamaMois.length - 1] : null;
  const nafamaAnnee = nafamaLastMois?.annee || annee;
  const nafamaMoisNum = nafamaLastMois?.mois || mois;
  const nafamaSemaines = nafamaPeriods?.semaines || [];
  const nafamaLastSem = nafamaSemaines.length ? nafamaSemaines[nafamaSemaines.length - 1] : null;

  const { data: nafamaSummaryM } = useQuery(
    ['nafama-pdvpage-monthly', nafamaAnnee, nafamaMoisNum],
    () => api.get(`/nafama/monthly/summary?annee=${nafamaAnnee}&mois=${nafamaMoisNum}`).then(r => r.data),
    { staleTime: 300000, enabled: service === 'NAFAMA' && periodeType === 'mensuel' && !!nafamaLastMois }
  );
  const { data: nafamaSummaryW } = useQuery(
    ['nafama-pdvpage-weekly', nafamaLastSem?.annee, nafamaLastSem?.semaine],
    () => api.get(`/nafama/weekly/summary?annee=${nafamaLastSem?.annee}&semaine=${nafamaLastSem?.semaine}`).then(r => r.data),
    { staleTime: 300000, enabled: service === 'NAFAMA' && periodeType === 'hebdo' && !!nafamaLastSem }
  );

  const activeDash = service === 'NAFAMA'
    ? (periodeType === 'mensuel'
        ? { total_pdvs: nafamaSummaryM?.nb_pdv_actifs || 0, active_pdvs: nafamaSummaryM?.nb_pdv_actifs || 0, inactive_pdvs: nafamaSummaryM?.nb_pdv_inactifs || 0, pdvs_sans_donnees: 0 }
        : { total_pdvs: nafamaSummaryW?.nb_pdv_actifs || 0, active_pdvs: nafamaSummaryW?.nb_pdv_actifs || 0, inactive_pdvs: nafamaSummaryW?.nb_pdv_inactifs || 0, pdvs_sans_donnees: 0 })
    : (periodeType === 'mensuel' ? dashboardMonthly : dashboardWeekly);

  // Stats dynamiques selon TOUS les filtres actifs (zone, type, statut, nouvelle_activation, dates)
  const actDates = nouvelleActivation ? getActDates() : {};
  const { data: dynamicStatsRaw } = useQuery(
    ['pdvs-stats-filtres', zone, typePdv, statut, nouvelleActivation, periodeAct, dateDebutAct, dateFinAct],
    () => api.get('/pdvs/stats', { params: { 
      ...(zone ? { zone } : {}), 
      ...(typePdv ? { type_pdv: typePdv } : {}),
      ...(statut ? { statut } : {}),
      ...(nouvelleActivation ? { nouvelle_activation: true, ...actDates } : {}),
    }}).then(r => r.data),
    { staleTime: 0, cacheTime: 0 }
  );

  // Pour les TC : stats filtrées depuis l'API stats avec teleconseillere
  const { data: telecStats } = useQuery(
    ['pdvs-stats-telec', teleNom],
    () => api.get('/pdvs/stats', { params: { teleconseillere: teleNom } }).then(r => r.data),
    { staleTime: 300000, enabled: !!teleNom }
  );

  // KPIs dynamiques — pour TC: depuis /pdvs/stats filtré, sinon depuis activeDash
  const dynamicStats = isTelec ? {
    total_pdvs: telecStats?.total_pdvs ?? 0,
    actifs: telecStats?.actifs ?? 0,
    inactifs: telecStats?.inactifs ?? 0,
    en_recuperation: telecStats?.en_recuperation ?? 0,
    nouvelles_creations: telecStats?.nouvelles_creations ?? 0,
    nouvelles_activations: telecStats?.nouvelles_activations ?? 0,
  } : nouvelleActivation ? {
    // Quand filtre Nouvelle Activation actif: tout concerne uniquement les PDV activés
    total_pdvs: dynamicStatsRaw?.total_pdvs ?? 0,
    actifs: dynamicStatsRaw?.actifs ?? 0,
    inactifs: dynamicStatsRaw?.inactifs ?? 0,
    en_recuperation: dynamicStatsRaw?.en_recuperation ?? 0,
    nouvelles_creations: dynamicStatsRaw?.nouvelles_creations ?? 0,
    nouvelles_activations: dynamicStatsRaw?.nouvelles_activations ?? 0,
  } : {
    total_pdvs: activeDash?.total_pdvs ?? dynamicStatsRaw?.total_pdvs ?? 0,
    actifs: activeDash?.active_pdvs ?? dynamicStatsRaw?.actifs ?? 0,
    inactifs: (activeDash?.inactive_pdvs ?? 0) + (activeDash?.pdvs_sans_donnees ?? 0),
    en_recuperation: dynamicStatsRaw?.en_recuperation ?? 0,
    nouvelles_creations: dynamicStatsRaw?.nouvelles_creations ?? 0,
    nouvelles_activations: dynamicStatsRaw?.nouvelles_activations ?? 0,
  };

  // Référentiel géographique (Paramètres → Zones & Localités) : alimente les filtres
  const { data: refLocalites = [] } = useQuery('localites',
    () => api.get('/localites').then(r => r.data).catch(() => []), { staleTime: 60000 }
  );
  const zonesRef = React.useMemo(() => (refLocalites || []).filter(l => l.type === 'ZONE').map(l => l.nom), [refLocalites]);
  const quartiersRef = React.useMemo(() => (refLocalites || []).filter(l => l.type === 'QUARTIER').map(l => l.nom), [refLocalites]);

  // Référentiel mis à jour (renommage / fusion) : si le quartier filtré n'existe plus,
  // on réinitialise le filtre pour ne pas rester bloqué sur une liste vide.
  React.useEffect(() => {
    if (!quartier || quartiersRef.length === 0) return;
    const existe = quartiersRef.some(q => String(q).trim().toLowerCase() === String(quartier).trim().toLowerCase());
    if (!existe) { setQuartier(''); setPage(0); }
  }, [quartiersRef, quartier]);
  const zones = React.useMemo(() => {
    const fromStats = statsBase?.pdvs_par_zone ? Object.keys(statsBase.pdvs_par_zone) : [];
    return Array.from(new Set([...fromStats, ...zonesRef])).sort((a, b) => String(a).localeCompare(String(b)));
  }, [statsBase, zonesRef]);

  const handleExportExcel = async () => {
    try {
      // Construire les params identiques à la liste (respecte tous les filtres actifs)
      const exportParams = { limit: 10000 };
      if (zone) exportParams.zone = zone;
      if (quartier) exportParams.quartier = quartier;
      if (statut) exportParams.statut = statut;
      if (typePdv) exportParams.type_pdv = typePdv;
      if (search) exportParams.search = search;
      if (nouvelleActivation) {
        exportParams.nouvelle_activation = true;
        Object.assign(exportParams, getActDates());
      }

      const allPDVs = await api.get('/pdvs', { params: exportParams }).then(r => r.data);

      const rows = allPDVs.map(p => ({
        'Numéro PDV': p.numero_pdv,
        'Nom': p.nom,
        'N° Personnel': p.numero_personnel || '',
        'Type': p.type_pdv,
        'Statut': p.statut,
        'Date d\'activation': p.date_activation || '',
        'Zone': p.zone || '',
        'Sous-zone': p.sous_zone || '',
        'Quartier': p.quartier || '',
        'Commune': p.commune || '',
        'Adresse': p.adresse || '',
        'Superviseur': p.superviseur || '',
        'Gestionnaire': p.gestionnaire || '',
        'Téléconseillère': p.teleconseillere || '',
        'Développeur': p.developpeur || '',
        'Gérant': p.nom_gerant || '',
        'Téléphone': p.telephone || '',
        'Email': p.email_contact || '',
        'Date Activation': p.date_activation_pdv || '',
        'Health Score': p.health_score?.toFixed(0) || 0,
        'Médaille': p.medaille || 'AUCUNE',
        'Notes': p.notes || '',
      }));

      const sheetName = nouvelleActivation ? 'Nouvelles Activations' : `PDVs ${service}`;
      const ws = XLSX.utils.json_to_sheet(rows);
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, ws, sheetName.slice(0, 31));
      const fileName = nouvelleActivation
        ? `nouvelles_activations_${periodeAct}_${new Date().toISOString().slice(0,10)}.xlsx`
        : `pdvs_export_${new Date().toISOString().slice(0,10)}.xlsx`;
      XLSX.writeFile(wb, fileName);
      toast.success(`${rows.length} PDVs exportés avec succès !`);
    } catch (err) {
      toast.error('Erreur lors de l\'export');
    }
  };

  return (
    <div className="page pdvs-page">
      {/* Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Points de Vente</h1>
          <p className="page-subtitle">{dynamicStats.total_pdvs || 0} PDVs enregistrés · {dynamicStats.actifs || 0} actifs</p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button className="btn btn-ghost btn-sm" onClick={handleExportExcel}><Download size={14}/> Exporter Excel</button>
          <button className="btn btn-primary btn-sm" onClick={() => setShowModal(true)}><Plus size={14}/> Nouvelle Activation</button>
        </div>
      </div>

      {/* Stats mini */}
      {/* ── Sélecteur de période ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', background: 'var(--surface)', borderRadius: 8, padding: 4, gap: 4 }}>
          <button onClick={() => setPeriodeType('mensuel')} style={{ padding: '6px 16px', borderRadius: 6, border: 'none', background: periodeType === 'mensuel' ? 'var(--primary)' : 'transparent', color: periodeType === 'mensuel' ? '#fff' : 'var(--text)', cursor: 'pointer', fontWeight: 600, fontSize: 13 }}>
            📅 Mensuel
          </button>
          <button onClick={() => setPeriodeType('hebdo')} style={{ padding: '6px 16px', borderRadius: 6, border: 'none', background: periodeType === 'hebdo' ? 'var(--primary)' : 'transparent', color: periodeType === 'hebdo' ? '#fff' : 'var(--text)', cursor: 'pointer', fontWeight: 600, fontSize: 13 }}>
            📆 Hebdomadaire
          </button>
        </div>
        {periodeType === 'mensuel' ? (
          <select value={selectedMois || mois} onChange={e => setSelectedMois(Number(e.target.value))} style={{ padding: '6px 12px', borderRadius: 8, border: '1px solid var(--border)', background: 'var(--surface)', color: 'var(--text)', fontSize: 13 }}>
            {moisDisponibles.map(m => (
              <option key={m.mois} value={m.mois}>{MOIS_NOMS[m.mois-1]} {m.annee}</option>
            ))}
          </select>
        ) : (
          <select value={selectedSemaine || lastSemaine} onChange={e => setSelectedSemaine(Number(e.target.value))} style={{ padding: '6px 12px', borderRadius: 8, border: '1px solid var(--border)', background: 'var(--surface)', color: 'var(--text)', fontSize: 13 }}>
            {semainesDisponibles.map(s => (
              <option key={s.semaine} value={s.semaine}>Semaine {s.semaine} · {s.annee}</option>
            ))}
          </select>
        )}
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          {periodeType === 'mensuel' ? `📊 ${MOIS_NOMS[(selectedMois||mois)-1]} ${annee}` : `📊 Semaine ${selectedSemaine||lastSemaine} · ${lastSemaineAnnee}`}
        </span>
      </div>

      {/* ── Sélecteur de service (comme dans OMY) ── */}
      <div style={{ display:'flex', gap:8, marginBottom:16, flexWrap:'wrap', alignItems:'center' }}>
        <span style={{ fontSize:12, color:'var(--text-secondary)', fontWeight:600 }}>Service :</span>
        {[
          { key: 'OMY',         label: 'PDV OMY',              color: '#FF6900' },
          { key: 'KAABU',       label: 'PDV KAABU',            color: '#00d68f' },
          { key: 'NAFAMA',      label: 'PDV NAFAMA',           color: '#a29bfe' },
          { key: 'ACTIVATIONS', label: '🆕 Nvelles Activations', color: '#3b82f6' },
        ].map(s => (
          <button key={s.key} onClick={() => {
            setService(s.key);
            setNouvelleActivation(s.key === 'ACTIVATIONS');
            setInactifPerf(false);
            setStatut('');
            setPage(0);
          }}
            style={{
              padding: '6px 18px', borderRadius: 8, border: `1px solid ${service === s.key ? s.color : 'var(--border)'}`,
              fontSize: 13, fontWeight: 700, cursor: 'pointer', transition: 'all 0.2s',
              background: service === s.key ? s.color : 'rgba(255,255,255,0.06)',
              color: service === s.key ? '#fff' : 'var(--text-secondary)',
            }}>
            {s.label}
          </button>
        ))}
        {service === 'NAFAMA' && (
          <span style={{ fontSize:11, color:'#a29bfe', fontStyle:'italic', marginLeft:8 }}>
            🟢 Données NAFAMA disponibles — Avr→Jul 2026
          </span>
        )}
        {service === 'KAABU' && (
          <span style={{ fontSize:11, color:'var(--text-secondary)', fontStyle:'italic', marginLeft:8 }}>
            ⚠️ Données KAABU non encore importées — affichage en attente
          </span>
        )}
        {service === 'ACTIVATIONS' && (
          <span style={{ fontSize:11, color:'#3b82f6', fontStyle:'italic', marginLeft:8 }}>
            🆕 PDV créés via le workflow de prospection (activation terrain)
          </span>
        )}
      </div>

      {/* ── Filtre Période (uniquement pour ACTIVATIONS) ── */}
      {service === 'ACTIVATIONS' && (
        <div style={{ background: 'rgba(0,0,0,0.2)', border: '1px solid rgba(59,130,246,0.2)', borderRadius: 12, padding: '12px 16px', marginBottom: 14 }}>
          <div style={{ fontSize: 11, color: '#8a8a9a', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.8, marginBottom: 10 }}>
            🗓️ Période d'analyse —{' '}
            <span style={{ color: '#3b82f6' }}>
              {periodeAct === 'aujourd_hui' ? "Aujourd'hui" : periodeAct === 'cette_semaine' ? 'Cette semaine' : periodeAct === 'ce_mois' ? 'Ce mois' : periodeAct === 'custom' ? `${dateDebutAct||'...'} → ${dateFinAct||'...'}` : 'Toute la période'}
            </span>
          </div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {[
              { key: 'tout',          label: 'Tout' },
              { key: 'aujourd_hui',   label: "☀️ Aujourd'hui" },
              { key: 'cette_semaine', label: '📆 Cette semaine' },
              { key: 'ce_mois',       label: '🗓️ Ce mois' },
              { key: 'custom',        label: '🔧 Personnalisé' },
            ].map(p => (
              <button key={p.key} onClick={() => { setPeriodeAct(p.key); setPage(0); }}
                style={{ padding: '6px 12px', borderRadius: 8, border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 700, transition: 'all 0.2s',
                  background: periodeAct === p.key ? '#3b82f6' : 'rgba(255,255,255,0.05)',
                  color: periodeAct === p.key ? '#fff' : '#8a8a9a',
                  boxShadow: periodeAct === p.key ? '0 4px 12px rgba(59,130,246,0.3)' : 'none' }}>
                {p.label}
              </button>
            ))}
          </div>
          {periodeAct === 'custom' && (
            <div style={{ display: 'flex', gap: 12, marginTop: 10, alignItems: 'center', flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <label style={{ fontSize: 12, color: '#8a8a9a', whiteSpace: 'nowrap' }}>Du :</label>
                <input type="date" value={dateDebutAct} onChange={e => { setDateDebutAct(e.target.value); setPage(0); }}
                  style={{ padding: '6px 10px', background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(59,130,246,0.3)', borderRadius: 8, color: '#fff', fontSize: 12, colorScheme: 'dark' }} />
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <label style={{ fontSize: 12, color: '#8a8a9a', whiteSpace: 'nowrap' }}>Au :</label>
                <input type="date" value={dateFinAct} onChange={e => { setDateFinAct(e.target.value); setPage(0); }}
                  style={{ padding: '6px 10px', background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(59,130,246,0.3)', borderRadius: 8, color: '#fff', fontSize: 12, colorScheme: 'dark' }} />
              </div>
              {(dateDebutAct || dateFinAct) && (
                <button onClick={() => { setDateDebutAct(''); setDateFinAct(''); setPage(0); }}
                  style={{ padding: '6px 12px', borderRadius: 8, border: '1px solid rgba(255,71,87,0.3)', background: 'rgba(255,71,87,0.1)', color: '#ff4757', cursor: 'pointer', fontSize: 12 }}>
                  ✕ Effacer
                </button>
              )}
            </div>
          )}
        </div>
      )}

      <div className="pdv-mini-stats mb-24">
        <div className="mini-stat-card" style={{ '--color': '#00d68f', cursor: 'pointer', outline: statut === '' ? '2px solid #00d68f' : 'none' }} onClick={() => { setStatut(''); setPage(0); }}>
          <span className="mini-stat-val">{dynamicStats.total_pdvs || 0}</span>
          <span className="mini-stat-label">Total PDVs</span>
        </div>
        <div className="mini-stat-card" style={{ '--color': '#10b981', cursor: 'pointer', outline: statut === 'ACTIF' ? '2px solid #10b981' : 'none' }} onClick={() => { setStatut(statut === 'ACTIF' ? '' : 'ACTIF'); setInactifPerf(false); setPage(0); }}>
          <span className="mini-stat-val">{dynamicStats.actifs || 0}</span>
          <span className="mini-stat-label">✅ Actifs</span>
        </div>
        <div className="mini-stat-card" style={{ '--color': '#ef4444', cursor: 'pointer', outline: inactifPerf ? '2px solid #ef4444' : 'none' }} onClick={() => { setInactifPerf(!inactifPerf); setStatut(''); setPage(0); }}>
          <span className="mini-stat-val">{dynamicStats.inactifs || 0}</span>
          <span className="mini-stat-label">🔴 Inactifs</span>
        </div>
        <div className="mini-stat-card" style={{ '--color': '#f59e0b', cursor: 'pointer', outline: statut === 'RECUPERATION' ? '2px solid #f59e0b' : 'none' }} onClick={() => { setStatut(statut === 'RECUPERATION' ? '' : 'RECUPERATION'); setPage(0); }}>
          <span className="mini-stat-val">{dynamicStats.en_recuperation || 0}</span>
          <span className="mini-stat-label">⚠️ Récupération</span>
        </div>
        <div className="mini-stat-card" style={{ '--color': '#3b82f6', cursor: 'pointer', outline: nouvelleActivation ? '2px solid #3b82f6' : 'none' }} onClick={() => { const next = !nouvelleActivation; setNouvelleActivation(next); setInactifPerf(false); setService(next ? 'ACTIVATIONS' : 'OMY'); setStatut(''); setPage(0); }}>
          <span className="mini-stat-val">{dynamicStats.nouvelles_activations || 0}</span>
          <span className="mini-stat-label">🆕 Nvelles Activations</span>
        </div>
      </div>

      {/* Filters */}
      <div className="pdv-filters card mb-16">
        <div className="filter-search">
          <Search size={15} className="search-icon"/>
          <input
            type="text"
            placeholder="Rechercher un PDV, numéro, quartier, superviseur..."
            value={search}
            onChange={e => { setSearch(e.target.value); setPage(0); }}
            style={{ paddingLeft: 36 }}
          />
        </div>
        <div className="filter-selects">
          <select value={zone} onChange={e => { setZone(e.target.value); setPage(0); }}>
            <option value="">Toutes les zones</option>
            {zones.map(z => <option key={z} value={z}>{z}</option>)}
          </select>
          <select value={quartier} onChange={e => { setQuartier(e.target.value); setPage(0); }}>
            <option value="">Tous les quartiers</option>
            {quartiersRef.map(q => <option key={q} value={q}>{q}</option>)}
          </select>
          <select value={statut} onChange={e => { setStatut(e.target.value); setPage(0); }}>
            <option value="">Tous les statuts</option>
            <option value="ACTIF">Actif</option>
            <option value="INACTIF">Inactif</option>
            <option value="RECUPERATION">Récupération</option>
          </select>
          <select value={typePdv} onChange={e => { setTypePdv(e.target.value); setPage(0); }}>
            <option value="">Tous les types</option>
            <option value="RS">RS</option>
            <option value="RSF">RSF</option>
            <option value="RNS">RNS</option>
            <option value="KIOSQUE">Kiosque</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>PDV</th>
                <th>Zone</th>
                <th>Type</th>
                <th>Single Wallet</th>
                <th>Quartier / Localité</th>
                <th>Superviseur</th>
                <th>Médaille</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                Array(8).fill(0).map((_, i) => (
                  <tr key={i}>
                    {Array(8).fill(0).map((_, j) => (
                      <td key={j}><div className="skeleton" style={{ height: 16, width: j === 0 ? 160 : 80 }}/></td>
                    ))}
                  </tr>
                ))
              ) : pdvs.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', padding: '40px', color: 'var(--text-secondary)' }}>
                    <Store size={32} style={{ opacity: 0.3, display: 'block', margin: '0 auto 10px' }}/>
                    Aucun PDV trouvé
                  </td>
                </tr>
              ) : (
                pdvs.map(pdv => (
                  <tr key={pdv.id} onClick={() => navigate(`/pdvs/${pdv.id}`)}>
                    <td>
                      <div>
                        <div style={{ fontWeight: 700, fontSize: 14, letterSpacing: '0.3px' }}>{pdv.numero_pdv}</div>
                        <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>{clean(pdv.nom) || pdv.numero_pdv}</div>
                      </div>
                    </td>
                    <td><span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{clean(pdv.zone) || '—'}</span></td>
                    <td>
                      <span className={`badge ${TYPE_CONFIG[pdv.type_pdv]?.className || 'badge-neutral'}`}>
                        {TYPE_CONFIG[pdv.type_pdv]?.label || pdv.type_pdv}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${pdv.single_wallet ? 'badge-success' : 'badge-neutral'}`}
                        style={{ fontSize: 11 }}>
                        {pdv.single_wallet ? '✓ OUI' : '✗ NON'}
                      </span>
                    </td>
                    <td><span style={{ fontSize: 12 }}>{clean(pdv.quartier) || '—'}</span></td>
                    <td><span style={{ fontSize: 12 }}>{clean(pdv.superviseur) || '—'}</span></td>
                    <td style={{ fontSize: 18 }}>{MEDAILLE[pdv.medaille] || ''}</td>
                    <td><ChevronRight size={16} style={{ color: 'var(--text-muted)' }}/></td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="pdv-pagination">
          <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            Page {page + 1} · {pdvs.length} résultats
          </span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-ghost btn-sm" onClick={() => setPage(p => Math.max(0, p-1))} disabled={page === 0}>← Préc.</button>
            <button className="btn btn-ghost btn-sm" onClick={() => setPage(p => p + 1)} disabled={pdvs.length < limit}>Suiv. →</button>
          </div>
        </div>
      </div>

      {/* Modal Nouveau PDV */}
      {showModal && (
        <NouveauPDVModal
          zones={zones}
          onClose={() => setShowModal(false)}
          onSuccess={() => {
            queryClient.invalidateQueries(['pdvs']);
            queryClient.invalidateQueries('pdv-stats');
          }}
        />
      )}
    </div>
  );
}
