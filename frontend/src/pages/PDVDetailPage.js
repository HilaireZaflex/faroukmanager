import React, { useState } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from 'react-query';
import { LineChart, Line, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';
import { Phone, MapPin, User, Zap, TrendingUp, TrendingDown, AlertTriangle, Edit2, Save, X, ArrowLeft, Trash2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import api from '../services/api';
import pdvService from '../services/pdvService';
import alertService from '../services/alertService';
import toast from 'react-hot-toast';
import { useLocalites, avecValeur } from '../components/common/localites';
import './PDVDetailPage.css';

// ── Composants UI du formulaire ────────────────────────────────────────────
function FormSection({ title, icon, children, cols = 2 }) {
  return (
    <div style={{ marginBottom: 20 }}>
      <div style={{ display:'flex', alignItems:'center', gap:8, marginBottom:12, paddingBottom:8, borderBottom:'2px solid rgba(255,105,0,0.25)' }}>
        <span style={{ fontSize:16 }}>{icon}</span>
        <span style={{ fontSize:12, fontWeight:800, color:'#FF6900', textTransform:'uppercase', letterSpacing:'1px' }}>{title}</span>
      </div>
      <div style={{ display:'grid', gridTemplateColumns:`repeat(${cols}, 1fr)`, gap:12 }}>
        {children}
      </div>
    </div>
  );
}

function FormLabel({ label, required, children }) {
  return (
    <div>
      <label style={{ fontSize:10, color:'#FF6900', display:'block', marginBottom:4, fontWeight:700, textTransform:'uppercase', letterSpacing:'0.5px' }}>
        {label}{required && <span style={{ color:'#ff4757', marginLeft:3 }}>*</span>}
      </label>
      {children}
    </div>
  );
}

function FormInput({ type='text', placeholder, value, onChange, required }) {
  return (
    <input type={type} placeholder={placeholder} value={value||''} onChange={onChange} required={required}
      style={{ width:'100%', padding:'9px 12px', borderRadius:8, border:'1px solid rgba(255,255,255,0.1)', background:'rgba(255,255,255,0.05)', color:'#fff', fontSize:13, outline:'none', boxSizing:'border-box' }} />
  );
}

function FormSelect({ value, onChange, children, required }) {
  return (
    <select value={value||''} onChange={onChange} required={required}
      style={{ width:'100%', padding:'9px 12px', borderRadius:8, border:'1px solid rgba(255,255,255,0.1)', background:'#1a1a2e', color:'#fff', fontSize:13, outline:'none', boxSizing:'border-box' }}>
      {children}
    </select>
  );
}

// ── Composants internes du formulaire (définis HORS du modal) ─────────────
function SectionTitle({ icon, title }) {
  return (
    <div style={{ display:'flex', alignItems:'center', gap:8, marginBottom:12, paddingBottom:8, borderBottom:'2px solid rgba(255,105,0,0.25)' }}>
      <span style={{ fontSize:16 }}>{icon}</span>
      <span style={{ fontSize:12, fontWeight:800, color:'#FF6900', textTransform:'uppercase', letterSpacing:'1px' }}>{title}</span>
    </div>
  );
}
function FL({ label, required, children, span }) {
  return (
    <div style={span ? { gridColumn:`span ${span}` } : {}}>
      <label style={{ fontSize:10, color:'#FF6900', display:'block', marginBottom:4, fontWeight:700, textTransform:'uppercase', letterSpacing:'0.5px' }}>
        {label}{required && <span style={{ color:'#ff4757', marginLeft:3 }}>*</span>}
      </label>
      {children}
    </div>
  );
}

// ── Modal Édition PDV ─────────────────────────────────────────────────────
function EditPDVModal({ pdv, onClose, onSuccess }) {
  const [form, setForm] = useState({
    nom:             pdv?.nom || '',
    type_pdv:        pdv?.type_pdv || 'RS',
    telephone:       pdv?.telephone || '',
    adresse:         pdv?.adresse || '',
    zone:            pdv?.zone || '',
    sous_zone:       pdv?.sous_zone || '',
    quartier:        pdv?.quartier || '',
    superviseur:     pdv?.superviseur || '',
    gestionnaire:    pdv?.gestionnaire || '',
    teleconseillere: pdv?.teleconseillere || '',
    developpeur:     pdv?.developpeur || '',
    statut:          pdv?.statut || 'ACTIF',
    date_activation: pdv?.date_activation ? pdv.date_activation.slice(0,10) : '',
    sim_au_bureau:   pdv?.sim_au_bureau || false,
    sim_coupee:      pdv?.sim_coupee || false,
    notes:           pdv?.notes || '',
  });
  const [loading, setLoading] = useState(false);
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

  const { data: equipe } = useQuery('equipe-edit', () =>
    api.get('/reseau/equipe').then(r => r.data).catch(() => ({ superviseurs:[], gestionnaires:[], developpeurs:[], teleconseilleres:[] })),
    { staleTime: 300000 }
  );
  const { zones, sousZones, quartiers } = useLocalites();

  // Filtrer superviseurs selon la zone sélectionnée
  const superviseursFiltres = form.zone
    ? (equipe?.superviseurs || []).filter(s => !s.zone || s.zone === form.zone || s.zone === '')
    : (equipe?.superviseurs || []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      // Nettoyer les champs vides → null pour éviter les erreurs Pydantic
      const payload = { ...form };
      if (!payload.date_activation) payload.date_activation = null;
      await api.put(`/pdvs/${pdv.id}`, payload);
      toast.success(`PDV "${form.nom}" mis à jour avec succès !`);
      onClose();
      onSuccess();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      const msg = Array.isArray(detail)
        ? detail.map(e => e.msg || JSON.stringify(e)).join(', ')
        : (typeof detail === 'string' ? detail : 'Erreur lors de la mise à jour');
      toast.error(msg);
    } finally { setLoading(false); }
  };

  const handleDelete = async () => {
    if (!window.confirm(`Supprimer définitivement le PDV "${pdv.nom}" ? Cette action est irréversible.`)) return;
    setLoading(true);
    try {
      await api.delete(`/pdvs/${pdv.id}`);
      toast.success('PDV supprimé');
      onSuccess();
      onClose();
    } catch { toast.error('Erreur lors de la suppression'); setLoading(false); }
  };

  const IS = { width:'100%', padding:'9px 12px', borderRadius:8, border:'1px solid rgba(255,255,255,0.1)', background:'rgba(255,255,255,0.05)', color:'#fff', fontSize:13, outline:'none', boxSizing:'border-box' };
  const SS = { ...IS, background:'#1a1a2e' };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div onClick={e => e.stopPropagation()}
        style={{ maxWidth:800, width:'95%', maxHeight:'92vh', overflowY:'auto', background:'#0f0f1a', borderRadius:16, padding:28, margin:'auto', marginTop:'4vh' }}>

        <div style={{ display:'flex', justifyContent:'space-between', alignItems:'center', marginBottom:24, paddingBottom:16, borderBottom:'2px solid rgba(255,105,0,0.3)' }}>
          <div>
            <div style={{ fontSize:11, color:'#FF6900', fontWeight:700, textTransform:'uppercase', letterSpacing:'1px', marginBottom:4 }}>Modification PDV</div>
            <div style={{ fontSize:20, fontWeight:900, color:'#fff' }}>{pdv?.numero_pdv} — {pdv?.nom}</div>
          </div>
          <button onClick={onClose} style={{ background:'rgba(255,255,255,0.05)', border:'none', borderRadius:8, width:36, height:36, cursor:'pointer', color:'#aaa', fontSize:20, display:'flex', alignItems:'center', justifyContent:'center' }}>
            <X size={18}/>
          </button>
        </div>

        <form onSubmit={handleSubmit}>

          <div style={{ marginBottom:20 }}>
            <SectionTitle icon="👤" title="Informations du Gérant" />
            <div style={{ display:'grid', gridTemplateColumns:'1fr 1fr', gap:12 }}>
              <FL label="Nom complet du gérant" required><input style={IS} placeholder="Nom complet" value={form.nom} onChange={e => set('nom', e.target.value)} required /></FL>
              <FL label="Téléphone gérant"><input style={IS} placeholder="+223 XX XX XX XX" value={form.telephone} onChange={e => set('telephone', e.target.value)} /></FL>
            </div>
          </div>

          <div style={{ marginBottom:20 }}>
            <SectionTitle icon="🏪" title="Informations du PDV" />
            <div style={{ display:'grid', gridTemplateColumns:'1fr 1fr 1fr', gap:12 }}>
              <FL label="Type PDV">
                <select style={SS} value={form.type_pdv} onChange={e => set('type_pdv', e.target.value)}>
                  {['RS','RSF','RNS','KIOSQUE'].map(t => <option key={t} value={t}>{t}</option>)}
                </select>
              </FL>
              <FL label="Statut">
                <select style={SS} value={form.statut} onChange={e => set('statut', e.target.value)}>
                  <option value="ACTIF">Actif</option>
                  <option value="INACTIF">Inactif</option>
                  <option value="RECUPERATION">Récupération</option>
                  <option value="DESACTIVE">Désactivé</option>
                </select>
              </FL>
              <FL label="Date d'activation">
                <input type="date" style={IS} value={form.date_activation} onChange={e => set('date_activation', e.target.value)} />
              </FL>
              <FL label="Adresse PDV" span={2}><input style={IS} placeholder="Adresse complète du PDV" value={form.adresse} onChange={e => set('adresse', e.target.value)} /></FL>
              <FL label="Quartier / Localité">
                <select style={SS} value={form.quartier} onChange={e => set('quartier', e.target.value)}>
                  <option value="">Sélectionner un quartier</option>
                  {avecValeur(quartiers, form.quartier).map(q => <option key={q} value={q}>{q}</option>)}
                </select>
              </FL>
            </div>
          </div>

          <div style={{ marginBottom:20 }}>
            <SectionTitle icon="📍" title="Zone et Territoire" />
            <div style={{ display:'grid', gridTemplateColumns:'1fr 1fr', gap:12 }}>
              <FL label="Zone" required>
                <select style={SS} value={form.zone} onChange={e => { set('zone', e.target.value); set('sous_zone', ''); set('superviseur', ''); }} required>
                  <option value="">Sélectionner une zone</option>
                  {avecValeur(zones, form.zone).map(z => <option key={z} value={z}>{z}</option>)}
                </select>
              </FL>
              <FL label="Sous-zone">
                <select style={SS} value={form.sous_zone} onChange={e => set('sous_zone', e.target.value)}>
                  <option value="">Sélectionner une sous-zone</option>
                  {avecValeur(sousZones, form.sous_zone).map(sz => <option key={sz} value={sz}>{sz}</option>)}
                </select>
              </FL>
            </div>
          </div>

          <div style={{ marginBottom:20 }}>
            <SectionTitle icon="👥" title="Equipe de suivi" />
            <div style={{ display:'grid', gridTemplateColumns:'1fr 1fr', gap:12 }}>
              <FL label="Superviseur">
                <select style={SS} value={form.superviseur} onChange={e => set('superviseur', e.target.value)}>
                  <option value="">Sélectionner un superviseur</option>
                  {superviseursFiltres.map(s => <option key={s.nom} value={s.nom}>{s.nom}</option>)}
                </select>
              </FL>
              <FL label="Gestionnaire">
                <select style={SS} value={form.gestionnaire} onChange={e => set('gestionnaire', e.target.value)}>
                  <option value="">Sélectionner un gestionnaire</option>
                  {(equipe?.gestionnaires || []).map(g => <option key={g.nom} value={g.nom}>{g.nom}</option>)}
                </select>
              </FL>
              <FL label="Téléconseillère">
                <select style={SS} value={form.teleconseillere} onChange={e => set('teleconseillere', e.target.value)}>
                  <option value="">Sélectionner une téléconseillère</option>
                  {(equipe?.teleconseilleres || []).map(t => <option key={t.nom} value={t.nom}>{t.nom}</option>)}
                </select>
              </FL>
              <FL label="Développeur">
                <select style={SS} value={form.developpeur} onChange={e => set('developpeur', e.target.value)}>
                  <option value="">Sélectionner un développeur</option>
                  {(equipe?.developpeurs || []).map(d => <option key={d.nom} value={d.nom}>{d.nom}</option>)}
                </select>
              </FL>
            </div>
          </div>

          <div style={{ marginBottom:20 }}>
            <SectionTitle icon="📱" title="Statut SIM" />
            <div style={{ display:'grid', gridTemplateColumns:'1fr 1fr', gap:12 }}>
              <label style={{ display:'flex', alignItems:'center', gap:10, cursor:'pointer', padding:'10px 12px', borderRadius:8, background:'rgba(255,255,255,0.03)', border:'1px solid rgba(255,255,255,0.08)' }}>
                <input type="checkbox" checked={form.sim_au_bureau} onChange={e => set('sim_au_bureau', e.target.checked)} style={{ width:18, height:18, accentColor:'#FF6900' }} />
                <span style={{ color:'#fff', fontSize:13 }}>SIM au bureau</span>
              </label>
              <label style={{ display:'flex', alignItems:'center', gap:10, cursor:'pointer', padding:'10px 12px', borderRadius:8, background:'rgba(255,255,255,0.03)', border:'1px solid rgba(255,255,255,0.08)' }}>
                <input type="checkbox" checked={form.sim_coupee} onChange={e => set('sim_coupee', e.target.checked)} style={{ width:18, height:18, accentColor:'#ff4757' }} />
                <span style={{ color:'#fff', fontSize:13 }}>SIM coupée</span>
              </label>
            </div>
          </div>

          <div style={{ marginBottom:24 }}>
            <SectionTitle icon="📝" title="Notes et Observations" />
            <textarea rows={3} value={form.notes} onChange={e => set('notes', e.target.value)}
              placeholder="Observations, remarques terrain..."
              style={{ ...IS, resize:'vertical' }} />
          </div>

          <div style={{ display:'flex', justifyContent:'space-between', alignItems:'center', paddingTop:16, borderTop:'1px solid rgba(255,255,255,0.08)' }}>
            <button type="button" onClick={handleDelete} disabled={loading}
              style={{ display:'flex', alignItems:'center', gap:6, padding:'9px 16px', borderRadius:8, border:'1px solid rgba(255,71,87,0.4)', background:'transparent', color:'#ff4757', fontSize:13, fontWeight:700, cursor:'pointer' }}>
              <Trash2 size={13}/> Supprimer
            </button>
            <div style={{ display:'flex', gap:10 }}>
              <button type="button" onClick={onClose}
                style={{ padding:'9px 20px', borderRadius:8, border:'1px solid rgba(255,255,255,0.15)', background:'transparent', color:'#aaa', fontSize:13, cursor:'pointer' }}>
                Annuler
              </button>
              <button type="submit" disabled={loading}
                style={{ display:'flex', alignItems:'center', gap:6, padding:'9px 24px', borderRadius:8, border:'none', background:'linear-gradient(135deg,#FF6900,#ff9500)', color:'#fff', fontSize:13, fontWeight:800, cursor: loading ? 'not-allowed' : 'pointer', opacity: loading ? 0.7 : 1 }}>
                <Save size={14}/> {loading ? 'Sauvegarde...' : 'Enregistrer les modifications'}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}

const MOIS_NOMS = ['', 'Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Jun', 'Jul', 'Aoû', 'Sep', 'Oct', 'Nov', 'Déc'];

function formatCA(value) {
  if (!value && value !== 0) return '—';
  return new Intl.NumberFormat('fr-FR').format(Math.round(value)) + ' FCFA';
}

function formatDate(dateStr) {
  if (!dateStr) return '—';
  const d = new Date(dateStr);
  return d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: '2-digit' });
}

// Gauge Health Score (semi-cercle)
function HealthScoreGauge({ score }) {
  const percentage = (score || 0) / 100;
  let color = '#00d68f';
  if (score < 40) color = '#ff4757';
  else if (score < 70) color = '#ffa502';

  return (
    <div style={{ textAlign: 'center', padding: '20px' }}>
      <div
        style={{
          width: '150px',
          height: '75px',
          margin: '0 auto',
          borderRadius: '150px 150px 0 0',
          background: `conic-gradient(${color} 0deg ${percentage * 180}deg, rgba(255,255,255,0.1) ${percentage * 180}deg 180deg)`,
          display: 'flex',
          alignItems: 'flex-start',
          justifyContent: 'center',
          paddingTop: '10px',
          position: 'relative',
        }}
      >
        <div
          style={{
            position: 'absolute',
            bottom: '-5px',
            left: '50%',
            transform: 'translateX(-50%)',
            fontSize: '24px',
            fontWeight: 700,
            color: color,
          }}
        >
          {score}
        </div>
      </div>
      <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '16px' }}>
        {score >= 70 ? '✅ Excellent' : score >= 40 ? '⚠️ À améliorer' : '🔴 Critique'}
      </div>
    </div>
  );
}

// ============ ONGLET 1: INFORMATIONS ============
function TabInformations({ pdv }) {
  return (
    <div>
      <div className="grid-2" style={{ gap: '24px', marginBottom: '24px' }}>
        {/* Colonne 1: Infos identité */}
        <div className="card">
          <h3 style={{ fontSize: '13px', fontWeight: 700, marginBottom: '16px', color: 'var(--primary)' }}>
            Informations Identité
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            <InfoRow label="Zone" value={pdv?.zone} />
            <InfoRow label="Sous-zone" value={pdv?.sous_zone} />
            <InfoRow label="Quartier / Localité" value={pdv?.quartier} />
            <InfoRow label="Adresse" value={pdv?.adresse} />
            <InfoRow label="Superviseur" value={pdv?.superviseur} />
            <InfoRow label="Gestionnaire" value={pdv?.gestionnaire} />
            <InfoRow label="Téléconseillère" value={pdv?.teleconseillere} />
            <InfoRow label="Développeur" value={pdv?.developpeur} />
            <InfoRow label="N° téléphone gérant" value={pdv?.numero_personnel} />
          </div>
        </div>

        {/* Colonne 2: Infos techniques */}
        <div className="card">
          <h3 style={{ fontSize: '13px', fontWeight: 700, marginBottom: '16px', color: 'var(--primary)' }}>
            Informations Techniques
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            <InfoRow label="Type PDV" value={pdv?.type_pdv} />
            <InfoRow label="Statut" value={pdv?.statut} badge />
            <InfoRow label="Date activation" value={formatDate(pdv?.date_activation)} />
            <InfoRow label="Numéro flotte" value={pdv?.numero_flotte ? '✅ Oui' : '❌ Non'} />
            <InfoRow label="SIM au bureau" value={pdv?.sim_au_bureau ? '✅ Oui' : '❌ Non'} />
            <InfoRow label="SIM coupée" value={pdv?.sim_coupee ? '⚠️ Oui' : '✅ Non'} />
            <InfoRow label="Nouvelle attribution" value={pdv?.nouvelle_creation ? '✅ Oui' : '❌ Non'} />
            <InfoRow label="Segment IA" value={pdv?.segment_ia} />
            <InfoRow label="Score risque" value={`${pdv?.score_risque || 0}/100`} />
            <InfoRow
              label="🗓️ Dernière modification"
              value={pdv?.updated_at ? new Date(pdv.updated_at).toLocaleDateString('fr-FR', { day:'2-digit', month:'long', year:'numeric', hour:'2-digit', minute:'2-digit' }) : (pdv?.date_mise_a_jour || '—')}
              style={{ marginTop: '8px', paddingTop: '8px', borderTop: '1px solid rgba(255,255,255,0.06)', fontWeight: 600, color: 'var(--primary)' }}
            />
          </div>
        </div>
      </div>
    </div>
  );
}

function InfoRow({ label, value, badge, style }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', paddingBottom: '8px', borderBottom: '1px solid rgba(255,255,255,0.02)', ...style }}>
      <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>{label}</span>
      {badge ? (
        <span
          className="badge"
          style={{
            background: 'var(--success-bg)',
            color: 'var(--success)',
            padding: '3px 10px',
          }}
        >
          {value || '—'}
        </span>
      ) : (
        <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-primary)' }}>{value || '—'}</span>
      )}
    </div>
  );
}

// ============ ONGLET 2: PERFORMANCES ============
function TabPerformances({ pdv }) {
  const [vue, setVue] = useState('mensuel');
  const mensuel = pdv?.historique_mensuel || [];
  const hebdo = pdv?.historique_hebdo || [];
  const liste = vue === 'mensuel' ? mensuel : hebdo;

  const valeur = (h) => (h.montant_transaction || h.ca || 0);
  const vals = liste.map(valeur);
  const caMax = vals.length ? Math.max(...vals) : 0;
  const caMin = vals.length ? Math.min(...vals) : 0;
  const caMoyenne = vals.length ? vals.reduce((s, v) => s + v, 0) / vals.length : 0;
  const caTotal = vals.reduce((s, v) => s + v, 0);

  if (!mensuel.length && !hebdo.length) {
    return (
      <div style={{ textAlign: 'center', padding: '60px 20px', color: 'var(--text-secondary)' }}>
        <div style={{ fontSize: 40, marginBottom: 12 }}>📊</div>
        <p style={{ fontSize: 15, fontWeight: 600 }}>Aucune donnée de performance disponible</p>
        <p style={{ fontSize: 13, marginTop: 8 }}>Les performances apparaîtront après le premier import mensuel.</p>
      </div>
    );
  }

  const kpiStyle = { padding: '16px', background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, textAlign: 'center' };
  const thStyle = { padding: '10px 12px', textAlign: 'left', color: '#8a8a9a', fontWeight: 600, whiteSpace: 'nowrap' };
  const btn = (actif) => ({
    padding: '8px 18px', borderRadius: 9, cursor: 'pointer', fontSize: 13, fontWeight: 700,
    border: `1px solid ${actif ? '#FF6900' : 'rgba(255,255,255,0.1)'}`,
    background: actif ? 'rgba(255,105,0,0.12)' : 'rgba(255,255,255,0.03)',
    color: actif ? '#FF6900' : '#8a8a9a',
  });

  return (
    <div>
      {/* Sélecteur Mensuel / Hebdomadaire */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 18, alignItems: 'center' }}>
        <button onClick={() => setVue('mensuel')} style={btn(vue === 'mensuel')}>📅 Mensuel ({mensuel.length})</button>
        <button onClick={() => setVue('hebdo')} style={btn(vue === 'hebdo')}>🗓️ Hebdomadaire ({hebdo.length})</button>
        <span style={{ fontSize: 11, color: '#64748b', marginLeft: 6 }}>
          {vue === 'hebdo' ? 'Performances par semaine (8 dernières)' : 'Performances par mois (12 derniers)'}
        </span>
      </div>

      {/* KPIs de la vue courante */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 14, marginBottom: 24 }}>
        <div style={kpiStyle}>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 8 }}>{vue === 'hebdo' ? 'CA Max / sem.' : 'CA Max'}</div>
          <div style={{ fontSize: 16, fontWeight: 700, color: '#00d68f' }}>{formatCA(caMax)}</div>
        </div>
        <div style={kpiStyle}>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 8 }}>{vue === 'hebdo' ? 'CA Min / sem.' : 'CA Min'}</div>
          <div style={{ fontSize: 16, fontWeight: 700, color: '#ff4757' }}>{formatCA(caMin)}</div>
        </div>
        <div style={kpiStyle}>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 8 }}>Moyenne</div>
          <div style={{ fontSize: 16, fontWeight: 700, color: '#FF6900' }}>{formatCA(caMoyenne)}</div>
        </div>
        <div style={kpiStyle}>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 8 }}>CA Total</div>
          <div style={{ fontSize: 16, fontWeight: 700, color: '#a29bfe' }}>{formatCA(caTotal)}</div>
        </div>
      </div>

      {/* Tableau */}
      {liste.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '40px 20px', color: 'var(--text-secondary)', fontSize: 13 }}>
          Aucune donnée {vue === 'hebdo' ? 'hebdomadaire' : 'mensuelle'} disponible
        </div>
      ) : (
        <div style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, overflow: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ background: 'rgba(255,255,255,0.04)' }}>
                {(vue === 'mensuel'
                  ? ['Année', 'Mois', 'CA', 'Nb Opérations', 'Dépôts', 'Retraits', 'Variation', 'Statut']
                  : ['Année', 'Semaine', 'CA', 'Nb Opérations', 'Variation', 'Statut']
                ).map(h => <th key={h} style={thStyle}>{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {liste.map((h, i) => (
                <tr key={i} style={{ borderBottom: '1px solid rgba(255,255,255,0.04)' }}>
                  <td style={{ padding: '10px 12px' }}>{h.annee}</td>
                  <td style={{ padding: '10px 12px' }}>{vue === 'mensuel' ? (MOIS_NOMS[h.mois] || h.mois) : `S${h.semaine}`}</td>
                  <td style={{ padding: '10px 12px', fontWeight: 600, color: '#FF6900' }}>{formatCA(valeur(h))}</td>
                  <td style={{ padding: '10px 12px', color: '#8a8a9a' }}>{h.nb_operations || '—'}</td>
                  {vue === 'mensuel' && (
                    <td style={{ padding: '10px 12px', color: '#8a8a9a' }}>{h.nb_depots ? `${h.nb_depots} (${((h.montant_depots || 0) / 1000000).toFixed(1)}M)` : '—'}</td>
                  )}
                  {vue === 'mensuel' && (
                    <td style={{ padding: '10px 12px', color: '#8a8a9a' }}>{h.nb_retraits ? `${h.nb_retraits} (${((h.montant_retraits || 0) / 1000000).toFixed(1)}M)` : '—'}</td>
                  )}
                  <td style={{ padding: '10px 12px' }}>
                    {h.taux_variation == null ? (
                      <span style={{ color: '#8a8a9a', fontWeight: 600 }}>—</span>
                    ) : (
                      <span style={{ color: h.taux_variation >= 0 ? '#00d68f' : '#ff4757', fontWeight: 600 }}>
                        {h.taux_variation >= 0 ? '+' : ''}{h.taux_variation.toFixed(1)}%
                      </span>
                    )}
                  </td>
                  <td style={{ padding: '10px 12px' }}>
                    <span style={{ fontSize: 11, fontWeight: 600, padding: '3px 8px', borderRadius: 6, background: h.est_actif ? 'rgba(0,214,143,0.15)' : 'rgba(255,71,87,0.15)', color: h.est_actif ? '#00d68f' : '#ff4757' }}>
                      {h.est_actif ? 'Actif' : 'Inactif'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ============ ONGLET 3: COURBES ============
function TabCourbes({ pdv }) {
  const monthly = (pdv?.historique_mensuel || []).map(m => ({ label: MOIS_NOMS[m.mois] || String(m.mois), value: m.ca || 0 }));
  const weekly = (pdv?.historique_hebdo || []).map(w => ({ label: `S${w.semaine}`, value: w.ca || 0 }));

  const TooltipCA = ({ active, payload, label }) => {
    if (!active || !payload?.length) return null;
    return (
      <div style={{ background: '#1a1a2e', border: '1px solid rgba(255,105,0,0.3)', borderRadius: 8, padding: '8px 12px', fontSize: 12 }}>
        <p style={{ color: '#8a8a9a', marginBottom: 4 }}>{label}</p>
        <p style={{ color: '#FF6900', fontWeight: 700 }}>{formatCA(payload[0].value)}</p>
      </div>
    );
  };

  const cardStyle = { background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 14, padding: '16px 20px', marginBottom: 16 };

  return (
    <div>
      {/* LineChart CA Mensuel */}
      <div style={cardStyle}>
        <h3 style={{ fontSize: 13, fontWeight: 700, marginBottom: 16, color: '#fff' }}>📈 CA Mensuel (12 derniers mois)</h3>
        {monthly.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '40px', color: '#8a8a9a', fontSize: 13 }}>Aucune donnée mensuelle disponible</div>
        ) : (
          <div style={{ width: '100%', height: 280 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={monthly} margin={{ top: 5, right: 20, left: 10, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" vertical={false} />
                <XAxis dataKey="label" tick={{ fill: '#8a8a9a', fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fill: '#8a8a9a', fontSize: 10 }} axisLine={false} tickLine={false} tickFormatter={v => `${(v/1000000).toFixed(1)}M`} width={50} />
                <Tooltip content={<TooltipCA />} />
                <Line type="monotone" dataKey="value" stroke="#FF6900" strokeWidth={2.5} dot={{ fill: '#FF6900', r: 4, stroke: '#0a0a1a', strokeWidth: 2 }} activeDot={{ r: 6 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* BarChart CA Hebdomadaire */}
      <div style={cardStyle}>
        <h3 style={{ fontSize: 13, fontWeight: 700, marginBottom: 16, color: '#fff' }}>📊 CA Hebdomadaire (8 dernières semaines)</h3>
        {weekly.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '40px', color: '#8a8a9a', fontSize: 13 }}>Aucune donnée hebdomadaire disponible</div>
        ) : (
          <div style={{ width: '100%', height: 260 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={weekly} margin={{ top: 5, right: 20, left: 10, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" vertical={false} />
                <XAxis dataKey="label" tick={{ fill: '#8a8a9a', fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fill: '#8a8a9a', fontSize: 10 }} axisLine={false} tickLine={false} tickFormatter={v => `${(v/1000000).toFixed(1)}M`} width={50} />
                <Tooltip content={<TooltipCA />} />
                <Bar dataKey="value" fill="#FF6900" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </div>
  );
}

// ============ ONGLET PIÈCES JOINTES ============
function TabPiecesJointes({ pdvId, numeroPdv, nomPdv }) {
  const { useQuery, useQueryClient } = require('react-query');
  const api = require('../services/api').default;
  const [prospectId, setProspectId] = useState(null);
  const [showUpload, setShowUpload] = useState(false);
  const [uploadKind, setUploadKind] = useState('PHOTO_LOCAL_FACADE');
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(null); // {id, filename}
  const qc = useQueryClient();

  const BACKEND = (process.env.REACT_APP_API_BASE_URL || '').replace(/\/api\/?$/, '');
  const KIND_LABELS = {
    PHOTO_LOCAL_FACADE: '🏪 Facade du local',
    PHOTO_LOCAL_INTERIEUR: '🏠 Int\u00e9rieur du local',
    PIECE_IDENTITE: '\uD83E\uDEAA Pi\u00e8ce d\'identit\u00e9',
    PHOTO_GERANT: '\uD83E\uDDD1 Photo du g\u00e9rant',
    AUTRE: '📎 Autre document',
  };
  const KIND_COLORS = {
    PHOTO_LOCAL_FACADE: '#FF6900',
    PHOTO_LOCAL_INTERIEUR: '#ffa502',
    PIECE_IDENTITE: '#3742fa',
    PHOTO_GERANT: '#00d68f',
    AUTRE: '#8a8a9a',
  };

  // Charger les pièces du prospect OMY activé via ce PDV
  const { data: pieces, isLoading, refetch } = useQuery(
    ['pieces-pdv', pdvId, numeroPdv],
    async () => {
      const resp = await api.get(`/prospects?activated_pdv_numero=${numeroPdv}&status=PUCE_ACTIVEE&limit=10`);
      const prospects = resp.data?.items || resp.data || [];
      if (!prospects.length) return [];
      const lastProspect = prospects[prospects.length - 1];
      setProspectId(lastProspect.id);
      const piecesResp = await api.get(`/prospects/${lastProspect.id}/attachments`);
      return piecesResp.data || [];
    },
    { staleTime: 60000, enabled: !!numeroPdv, retry: false }
  );

  const handleUpload = async (files) => {
    if (!files || files.length === 0) return;
    if (!prospectId) { setUploadMsg('❌ Aucun prospect activé lié à ce PDV'); return; }
    setUploading(true);
    setUploadMsg('');
    let success = 0, fail = 0;
    for (const file of files) {
      try {
        const fd = new FormData();
        fd.append('file', file);
        fd.append('kind', uploadKind);
        await api.post(`/prospects/${prospectId}/attachments`, fd, { headers: { 'Content-Type': 'multipart/form-data' } });
        success++;
      } catch (e) { fail++; }
    }
    setUploading(false);
    setUploadMsg(fail === 0 ? `✅ ${success} fichier${success > 1 ? 's' : ''} ajout\u00e9${success > 1 ? 's' : ''} avec succ\u00e8s` : `⚠️ ${success} ajout\u00e9(s), ${fail} \u00e9chec(s)`);
    refetch();
    setTimeout(() => setUploadMsg(''), 5000);
  };

  const getFileUrl = (p) => {
    if (p.url) {
      // Le backend retourne /static/uploads/... mais le vrai chemin est /uploads/...
      const path = p.url.replace('/static/', '/');
      return `${BACKEND}${path}`;
    }
    return `${BACKEND}/uploads/prospects/${p.file_path?.split('/')?.slice(-2)?.join('/') || p.filename || p.file_name}`;
  };

  if (isLoading) return <div style={{ textAlign: 'center', padding: 40, color: '#8a8a9a' }}>Chargement des pi\u00e8ces...</div>;

  return (
    <div>
      {/* Header avec compteur + bouton upload */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <div style={{ padding: '10px 16px', background: 'rgba(255,105,0,0.06)', border: '1px solid rgba(255,105,0,0.2)', borderRadius: 10, fontSize: 13, color: '#FF6900' }}>
          📎 <strong>{pieces?.length || 0} pi\u00e8ce{(pieces?.length || 0) !== 1 ? 's' : ''} jointe{(pieces?.length || 0) !== 1 ? 's' : ''}</strong> — <span style={{ color: '#94a3b8' }}>{nomPdv || numeroPdv}</span>
        </div>
        <button onClick={() => setShowUpload(!showUpload)}
          style={{ padding: '9px 18px', background: 'linear-gradient(135deg, #FF6900, #ff9500)', border: 'none', borderRadius: 10, color: '#fff', fontSize: 13, fontWeight: 700, cursor: 'pointer', boxShadow: '0 4px 12px rgba(255,105,0,0.3)' }}>
          {showUpload ? '✕ Fermer' : '+ Ajouter des pi\u00e8ces'}
        </button>
      </div>

      {/* Zone upload */}
      {showUpload && (
        <div style={{ background: 'rgba(255,105,0,0.06)', border: '1px solid rgba(255,105,0,0.2)', borderRadius: 14, padding: '20px 20px', marginBottom: 20 }}>
          <h4 style={{ color: '#FF6900', margin: '0 0 14px 0', fontSize: 14 }}>📤 Importer des pi\u00e8ces jointes</h4>

          {/* Type de document */}
          <div style={{ marginBottom: 14 }}>
            <label style={{ fontSize: 11, color: '#8a8a9a', textTransform: 'uppercase', letterSpacing: 0.8, display: 'block', marginBottom: 6 }}>Type de document</label>
            <select value={uploadKind} onChange={e => setUploadKind(e.target.value)}
              style={{ width: '100%', padding: '9px 12px', background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,105,0,0.3)', borderRadius: 8, color: '#e2e8f0', fontSize: 13, cursor: 'pointer', outline: 'none' }}>
              {Object.entries(KIND_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>

          {/* Zone drag & drop */}
          <div
            style={{ border: '2px dashed rgba(255,105,0,0.4)', borderRadius: 12, padding: '30px 20px', textAlign: 'center', cursor: 'pointer', position: 'relative' }}
            onDragOver={e => { e.preventDefault(); e.currentTarget.style.borderColor = '#FF6900'; e.currentTarget.style.background = 'rgba(255,105,0,0.08)'; }}
            onDragLeave={e => { e.currentTarget.style.borderColor = 'rgba(255,105,0,0.4)'; e.currentTarget.style.background = 'transparent'; }}
            onDrop={e => { e.preventDefault(); e.currentTarget.style.borderColor = 'rgba(255,105,0,0.4)'; e.currentTarget.style.background = 'transparent'; handleUpload(Array.from(e.dataTransfer.files)); }}
            onClick={() => document.getElementById('pdv-file-input').click()}>
            <input id="pdv-file-input" type="file" multiple accept="image/*,.pdf" style={{ display: 'none' }}
              onChange={e => handleUpload(Array.from(e.target.files))} />
            <div style={{ fontSize: 36, marginBottom: 8 }}>{uploading ? '⏳' : '📤'}</div>
            <div style={{ fontSize: 13, color: '#94a3b8', fontWeight: 600 }}>
              {uploading ? 'Envoi en cours...' : 'Cliquez ou glissez vos fichiers ici'}
            </div>
            <div style={{ fontSize: 11, color: '#64748b', marginTop: 6 }}>JPG, PNG, PDF · max 10 Mo par fichier · plusieurs fichiers accept\u00e9s</div>
          </div>

          {uploadMsg && (
            <div style={{ marginTop: 12, padding: '10px 14px', background: uploadMsg.startsWith('✅') ? 'rgba(34,197,94,0.1)' : 'rgba(255,165,0,0.1)', border: `1px solid ${uploadMsg.startsWith('✅') ? 'rgba(34,197,94,0.3)' : 'rgba(255,165,0,0.3)'}`, borderRadius: 8, fontSize: 13, color: uploadMsg.startsWith('✅') ? '#22c55e' : '#ffa502' }}>
              {uploadMsg}
            </div>
          )}
        </div>
      )}

      {/* Modal confirmation suppression */}
      {confirmDelete && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.7)', zIndex: 9999, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 20 }}>
          <div style={{ background: '#1a1f36', border: '1px solid rgba(255,71,87,0.3)', borderRadius: 16, padding: '28px 32px', maxWidth: 420, width: '100%', boxShadow: '0 20px 60px rgba(0,0,0,0.6)' }}>
            <div style={{ fontSize: 40, textAlign: 'center', marginBottom: 16 }}>🗑️</div>
            <h3 style={{ color: '#fff', fontSize: 18, fontWeight: 800, textAlign: 'center', margin: '0 0 8px' }}>{"Supprimer la pi\u00e8ce jointe"}</h3>
            <p style={{ color: '#94a3b8', fontSize: 13, textAlign: 'center', margin: '0 0 24px', lineHeight: 1.6 }}>
              {"Voulez-vous supprimer "}<strong style={{ color: '#ff4757' }}>{confirmDelete.filename}</strong>{" ? Cette action est irr\u00e9versible."}
            </p>
            <div style={{ display: 'flex', gap: 12 }}>
              <button onClick={() => setConfirmDelete(null)}
                style={{ flex: 1, padding: '11px', background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.12)', borderRadius: 10, color: '#94a3b8', fontSize: 14, fontWeight: 700, cursor: 'pointer' }}>
                Annuler
              </button>
              <button onClick={async () => {
                  try {
                    await api.delete(`/prospects/attachments/${confirmDelete.id}`);
                    setConfirmDelete(null);
                    refetch();
                  } catch(e) { setConfirmDelete(null); setUploadMsg('❌ Erreur lors de la suppression'); }
                }}
                style={{ flex: 1, padding: '11px', background: 'linear-gradient(135deg, #ff4757, #ff6b81)', border: 'none', borderRadius: 10, color: '#fff', fontSize: 14, fontWeight: 700, cursor: 'pointer' }}>
                🗑️ Supprimer
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Galerie des pièces */}
      {!pieces?.length ? (
        <div style={{ textAlign: 'center', padding: '60px 20px', color: '#8a8a9a' }}>
          <div style={{ fontSize: 40, marginBottom: 12 }}>📎</div>
          <p style={{ fontWeight: 600, fontSize: 15 }}>Aucune pi\u00e8ce jointe pour ce PDV</p>
          <p style={{ fontSize: 13, marginTop: 8, color: '#64748b' }}>Cliquez sur "+ Ajouter des pi\u00e8ces" pour importer les documents.</p>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: 14 }}>
          {pieces.map((p, i) => {
            const fname = p.filename || p.file_name || '';
            const isImage = p.mime_type?.startsWith('image/') || /\.(jpg|jpeg|png|gif|webp)$/i.test(fname);
            const isPdf = p.mime_type === 'application/pdf' || /\.pdf$/i.test(fname);
            const fileUrl = getFileUrl(p);
            const color = KIND_COLORS[p.kind] || '#8a8a9a';
            return (
              <div key={i} style={{ background: 'rgba(255,255,255,0.02)', border: `1px solid ${color}30`, borderRadius: 12, overflow: 'hidden', borderTop: `3px solid ${color}` }}>
                <div style={{ height: 160, background: 'rgba(0,0,0,0.3)', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
                  {isImage ? (
                    <img src={fileUrl} alt={fname} style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      onError={e => { e.target.style.display='none'; e.target.nextSibling.style.display='flex'; }} />
                  ) : null}
                  <div style={{ display: isImage ? 'none' : 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, color: '#8a8a9a' }}>
                    <span style={{ fontSize: 40 }}>{isPdf ? '📄' : '📎'}</span>
                    <span style={{ fontSize: 11 }}>{fname}</span>
                  </div>
                </div>
                <div style={{ padding: '10px 12px' }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color, marginBottom: 4 }}>{KIND_LABELS[p.kind] || p.kind}</div>
                  <div style={{ fontSize: 11, color: '#8a8a9a', marginBottom: 8, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{fname}</div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <a href={fileUrl} target="_blank" rel="noopener noreferrer"
                      style={{ flex: 1, padding: '6px 10px', background: `${color}15`, border: `1px solid ${color}40`, borderRadius: 7, color, fontSize: 11, fontWeight: 700, textAlign: 'center', textDecoration: 'none' }}>
                      👁️ Voir
                    </a>
                    <button onClick={() => setConfirmDelete({ id: p.id, filename: fname })}
                      style={{ padding: '6px 10px', background: 'rgba(255,71,87,0.1)', border: '1px solid rgba(255,71,87,0.3)', borderRadius: 7, color: '#ff4757', fontSize: 11, fontWeight: 700, cursor: 'pointer' }}>
                      🗑️
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ============ ONGLET APPELS TC ============
function TabAppelsTc({ numeroPdv, nomPdv }) {
  const { useQuery } = require('react-query');
  const api = require('../services/api').default;

  const STATUT_ICONS = {
    JOIGNABLE_PROMESSE: '✅', JOIGNABLE_PAS_INTERESSE: '📞',
    JOIGNABLE_DEJA_ACTIF: '🔄', NON_JOIGNABLE_HORS_ZONE: '📵',
    NON_JOIGNABLE_PAS_REPONSE: '🔕', NUMERO_INCORRECT: '❌',
    PDV_FERME: '🏪', RAPPEL_PROGRAMME: '📅',
  };
  const STATUT_COLORS = {
    JOIGNABLE_PROMESSE: '#22c55e', JOIGNABLE_DEJA_ACTIF: '#00d68f',
    JOIGNABLE_PAS_INTERESSE: '#ffa502', RAPPEL_PROGRAMME: '#a29bfe',
    NON_JOIGNABLE_HORS_ZONE: '#ff4757', NON_JOIGNABLE_PAS_REPONSE: '#ff4757',
    NUMERO_INCORRECT: '#ff4757', PDV_FERME: '#8a8a9a',
  };

  const { data: appels, isLoading } = useQuery(
    ['appels-tc-pdv-detail', numeroPdv],
    () => api.get(`/appels-tc/pdv/${numeroPdv}`).then(r => r.data),
    { staleTime: 30000, enabled: !!numeroPdv, retry: false }
  );

  if (isLoading) return <div style={{ textAlign: 'center', padding: 40, color: '#8a8a9a' }}>Chargement...</div>;

  const statsCounts = {};
  (appels || []).forEach(a => {
    statsCounts[a.statut] = (statsCounts[a.statut] || 0) + 1;
  });

  const positifs = (statsCounts['JOIGNABLE_PROMESSE'] || 0) + (statsCounts['JOIGNABLE_DEJA_ACTIF'] || 0);
  const total = (appels || []).length;
  const tauxJoign = total > 0 ? Math.round(positifs / total * 100) : 0;

  return (
    <div>
      {/* KPIs */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 12, marginBottom: 20 }}>
        {[
          { label: 'Total Appels', value: total, color: '#3742fa', icon: '📞' },
          { label: 'Joignables', value: positifs, color: '#22c55e', icon: '✅' },
          { label: 'Non Joignables', value: (statsCounts['NON_JOIGNABLE_PAS_REPONSE'] || 0) + (statsCounts['NON_JOIGNABLE_HORS_ZONE'] || 0), color: '#ff4757', icon: '📵' },
          { label: 'Taux Joignabilité', value: `${tauxJoign}%`, color: tauxJoign >= 50 ? '#22c55e' : '#ffa502', icon: '📊' },
        ].map((k, i) => (
          <div key={i} style={{ padding: '14px 16px', background: 'rgba(0,0,0,0.25)', border: `1px solid rgba(255,255,255,0.07)`, borderLeft: `4px solid ${k.color}`, borderRadius: 12, textAlign: 'center' }}>
            <div style={{ fontSize: 22, marginBottom: 6 }}>{k.icon}</div>
            <div style={{ fontSize: 22, fontWeight: 900, color: k.color }}>{k.value}</div>
            <div style={{ fontSize: 11, color: '#8a8a9a', marginTop: 4 }}>{k.label}</div>
          </div>
        ))}
      </div>

      {/* Liste des appels */}
      {!appels?.length ? (
        <div style={{ textAlign: 'center', padding: '60px 20px', color: '#8a8a9a' }}>
          <div style={{ fontSize: 40, marginBottom: 12 }}>📵</div>
          <p style={{ fontWeight: 600, fontSize: 15 }}>Aucun appel TC enregistré pour ce PDV</p>
          <p style={{ fontSize: 13, marginTop: 8 }}>Les téléconseillères n'ont pas encore appelé ce PDV.</p>
        </div>
      ) : (
        <div style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.07)', borderRadius: 14, overflow: 'hidden' }}>
          <div style={{ padding: '12px 20px', borderBottom: '1px solid rgba(255,255,255,0.06)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: 13, fontWeight: 700 }}>📞 Historique des Appels TC — {nomPdv || numeroPdv}</span>
            <span style={{ fontSize: 12, color: '#3742fa' }}>{total} appel{total > 1 ? 's' : ''}</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>
            {appels.map((a, i) => {
              const color = STATUT_COLORS[a.statut] || '#8a8a9a';
              const icon = STATUT_ICONS[a.statut] || '📞';
              return (
                <div key={i} style={{ display: 'flex', gap: 14, padding: '14px 20px', borderBottom: '1px solid rgba(255,255,255,0.04)', background: i % 2 === 0 ? 'transparent' : 'rgba(255,255,255,0.01)' }}>
                  {/* Timeline dot */}
                  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', flexShrink: 0 }}>
                    <div style={{ width: 36, height: 36, borderRadius: '50%', background: `${color}20`, border: `2px solid ${color}40`, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 16 }}>{icon}</div>
                    {i < appels.length - 1 && <div style={{ width: 2, flex: 1, background: 'rgba(255,255,255,0.06)', marginTop: 4 }} />}
                  </div>
                  <div style={{ flex: 1 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 6 }}>
                      <div>
                        <span style={{ fontWeight: 700, fontSize: 13, color }}>{a.statut_label}</span>
                        <span style={{ marginLeft: 10, fontSize: 11, padding: '2px 7px', borderRadius: 5, background: a.indicateur === 'OMY' ? 'rgba(255,105,0,0.2)' : a.indicateur === 'NAFAMA' ? 'rgba(0,214,143,0.2)' : 'rgba(162,155,254,0.2)', color: a.indicateur === 'OMY' ? '#FF6900' : a.indicateur === 'NAFAMA' ? '#00d68f' : '#a29bfe', fontWeight: 700 }}>{a.indicateur}</span>
                      </div>
                      <div style={{ fontSize: 11, color: '#8a8a9a', textAlign: 'right' }}>
                        <div>{new Date(a.created_at).toLocaleDateString('fr-FR', { day: '2-digit', month: 'short', year: 'numeric' })}</div>
                        <div>{new Date(a.created_at).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}</div>
                      </div>
                    </div>
                    <div style={{ fontSize: 12, color: '#a29bfe', marginBottom: a.commentaire ? 6 : 0 }}>
                      👤 {a.tc_nom || '—'}
                    </div>
                    {a.commentaire && (
                      <div style={{ fontSize: 12, color: '#94a3b8', background: 'rgba(255,255,255,0.03)', borderRadius: 8, padding: '8px 12px', borderLeft: `3px solid ${color}40` }}>
                        💬 {a.commentaire}
                      </div>
                    )}
                    {a.date_rappel && (
                      <div style={{ fontSize: 11, color: '#a29bfe', marginTop: 6 }}>
                        📅 Rappel prévu : {new Date(a.date_rappel).toLocaleDateString('fr-FR')}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

// ============ ONGLET NAFAMA ============
function TabNafama({ numeroPdv }) {

  const { data: monthly, isLoading: loadM } = useQuery(
    ['nafama-pdv-monthly', numeroPdv],
    () => api.get(`/nafama/pdv/${numeroPdv}/monthly-history`).then(r => r.data),
    { staleTime: 300000, enabled: !!numeroPdv, retry: false }
  );
  const { data: weekly, isLoading: loadW } = useQuery(
    ['nafama-pdv-weekly', numeroPdv],
    () => api.get(`/nafama/pdv/${numeroPdv}/weekly-history`).then(r => r.data),
    { staleTime: 300000, enabled: !!numeroPdv, retry: false }
  );

  const fmtCA = v => v ? new Intl.NumberFormat('fr-FR').format(Math.round(v)) + ' F' : '—';
  const isLoading = loadM || loadW;

  if (isLoading) return <div style={{ textAlign:'center', padding:40, color:'#8a8a9a' }}>Chargement des données NAFAMA...</div>;
  if (!monthly?.length && !weekly?.length) return (
    <div style={{ textAlign:'center', padding:60, color:'#8a8a9a' }}>
      <div style={{ fontSize:40, marginBottom:12 }}>🟢</div>
      <p style={{ fontSize:15, fontWeight:600 }}>Ce PDV n'a pas de transactions NAFAMA enregistrées.</p>
    </div>
  );

  const caMax = monthly?.length ? Math.max(...monthly.map(h => h.ca)) : 0;
  const caTotal = monthly?.reduce((s, h) => s + h.ca, 0) || 0;
  const nbMoisActifs = monthly?.length || 0;

  return (
    <div>
      {/* KPIs */}
      <div style={{ display:'grid', gridTemplateColumns:'repeat(3,1fr)', gap:14, marginBottom:20 }}>
        {[
          { label:'CA Total NAFAMA', value: fmtCA(caTotal), color:'#00d68f' },
          { label:'CA Max (meilleur mois)', value: fmtCA(caMax), color:'#ffa502' },
          { label:'Mois Actifs', value: nbMoisActifs, color:'#a29bfe' },
        ].map((k,i) => (
          <div key={i} style={{ padding:'16px 18px', background:'rgba(0,0,0,0.25)', border:`1px solid rgba(0,214,143,0.15)`, borderLeft:`4px solid ${k.color}`, borderRadius:12 }}>
            <div style={{ fontSize:11, color:'#8a8a9a', textTransform:'uppercase', letterSpacing:0.8, marginBottom:6 }}>{k.label}</div>
            <div style={{ fontSize:22, fontWeight:800, color:k.color }}>{k.value}</div>
          </div>
        ))}
      </div>

      {/* Historique Mensuel */}
      {monthly?.length > 0 && (
        <div style={{ background:'rgba(255,255,255,0.02)', border:'1px solid rgba(255,255,255,0.07)', borderRadius:14, overflow:'hidden', marginBottom:16 }}>
          <div style={{ padding:'12px 20px', borderBottom:'1px solid rgba(255,255,255,0.06)' }}>
            <span style={{ fontSize:13, fontWeight:700 }}>📅 Historique Mensuel NAFAMA</span>
          </div>
          <div style={{ overflowX:'auto' }}>
            <table style={{ width:'100%', borderCollapse:'collapse', fontSize:12 }}>
              <thead>
                <tr style={{ background:'rgba(255,255,255,0.03)' }}>
                  <th style={{ padding:'10px 14px', textAlign:'left', color:'#8a8a9a' }}>Période</th>
                  <th style={{ padding:'10px 14px', textAlign:'right', color:'#00d68f' }}>CA NAFAMA</th>
                  <th style={{ padding:'10px 14px', textAlign:'center', color:'#8a8a9a' }}>Jours actifs</th>
                </tr>
              </thead>
              <tbody>
                {monthly.map((h,i) => (
                  <tr key={i} style={{ borderBottom:'1px solid rgba(255,255,255,0.04)' }}>
                    <td style={{ padding:'10px 14px', fontWeight:600 }}>{h.label}</td>
                    <td style={{ padding:'10px 14px', textAlign:'right', fontWeight:700, color:'#00d68f' }}>{fmtCA(h.ca)}</td>
                    <td style={{ padding:'10px 14px', textAlign:'center', color:'#8a8a9a' }}>{h.nb_jours}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Historique Hebdomadaire */}
      {weekly?.length > 0 && (
        <div style={{ background:'rgba(255,255,255,0.02)', border:'1px solid rgba(255,255,255,0.07)', borderRadius:14, overflow:'hidden' }}>
          <div style={{ padding:'12px 20px', borderBottom:'1px solid rgba(255,255,255,0.06)' }}>
            <span style={{ fontSize:13, fontWeight:700 }}>📆 Historique Hebdomadaire NAFAMA</span>
          </div>
          <div style={{ overflowX:'auto' }}>
            <table style={{ width:'100%', borderCollapse:'collapse', fontSize:12 }}>
              <thead>
                <tr style={{ background:'rgba(255,255,255,0.03)' }}>
                  <th style={{ padding:'10px 14px', textAlign:'left', color:'#8a8a9a' }}>Semaine</th>
                  <th style={{ padding:'10px 14px', textAlign:'right', color:'#00d68f' }}>CA NAFAMA</th>
                  <th style={{ padding:'10px 14px', textAlign:'center', color:'#8a8a9a' }}>Jours actifs</th>
                </tr>
              </thead>
              <tbody>
                {weekly.map((h,i) => (
                  <tr key={i} style={{ borderBottom:'1px solid rgba(255,255,255,0.04)' }}>
                    <td style={{ padding:'10px 14px', fontWeight:600 }}>{h.label} · {h.annee}</td>
                    <td style={{ padding:'10px 14px', textAlign:'right', fontWeight:700, color:'#00d68f' }}>{fmtCA(h.ca)}</td>
                    <td style={{ padding:'10px 14px', textAlign:'center', color:'#8a8a9a' }}>{h.nb_jours}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

// ============ ONGLET 4: ACTIONS TERRAIN ============
function TabActionsTerrain({ pdv }) {
  const queryClient = useQueryClient();
  const [actionForm, setActionForm] = useState({ type_action: 'appel', resultat: '', notes: '' });

  const { data: actions = [], isLoading } = useQuery({
    queryKey: ['alerts/actions', pdv?.id],
    queryFn: () => alertService.getActions(pdv?.id),
    enabled: !!pdv?.id,
  });

  const createActionMutation = useMutation({
    mutationFn: (data) => alertService.createAction(data),
    onSuccess: () => {
      queryClient.invalidateQueries(['alerts/actions', pdv?.id]);
      setActionForm({ type_action: 'appel', resultat: '', notes: '' });
    },
  });

  const handleCreateAction = () => {
    createActionMutation.mutate({
      pdv_id: pdv?.id,
      type_action: actionForm.type_action,
      resultat: actionForm.resultat,
      notes: actionForm.notes,
    });
  };

  const getActionIcon = (type) => {
    switch (type) {
      case 'appel':
        return '📞';
      case 'visite':
        return '🚗';
      case 'whatsapp':
        return '💬';
      default:
        return '📋';
    }
  };

  const getResultatBadge = (resultat) => {
    let bg = 'var(--warning-bg)',
      color = 'var(--warning)';
    if (resultat === 'succes') (bg = 'var(--success-bg)'), (color = 'var(--success)');
    else if (resultat === 'echec') (bg = 'var(--danger-bg)'), (color = 'var(--danger)');
    return { background: bg, color: color };
  };

  return (
    <div>
      {/* Timeline */}
      {isLoading ? (
        <div style={{ padding: '40px', textAlign: 'center', color: 'var(--text-secondary)' }}>Chargement des actions...</div>
      ) : actions.length > 0 ? (
        <div className="timeline" style={{ marginBottom: '24px' }}>
          {actions.map((action, i) => (
            <div key={i} className="timeline-item">
              <div className="timeline-marker">{getActionIcon(action.type_action)}</div>
              <div className="timeline-content">
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
                  <div style={{ fontWeight: 600, fontSize: '13px' }}>{action.type_action.toUpperCase()}</div>
                  <span className="badge" style={getResultatBadge(action.resultat)}>
                    {action.resultat === 'succes' ? '✅ Succès' : action.resultat === 'echec' ? '❌ Échec' : '📵 Non joint'}
                  </span>
                </div>
                <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '8px' }}>
                  {formatDate(action.date_action)}
                </div>
                <p style={{ fontSize: '12px', color: 'var(--text-primary)' }}>{action.notes || '(Pas de notes)'}</p>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div style={{ padding: '24px', textAlign: 'center', color: 'var(--text-secondary)', marginBottom: '24px' }}>
          Aucune action enregistrée
        </div>
      )}

      {/* Formulaire */}
      <div className="card">
        <h3 style={{ fontSize: '13px', fontWeight: 700, marginBottom: '16px' }}>Enregistrer une nouvelle action</h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div>
            <label style={{ fontSize: '12px', color: 'var(--text-secondary)', display: 'block', marginBottom: '6px' }}>
              Type d'action
            </label>
            <select value={actionForm.type_action} onChange={(e) => setActionForm({ ...actionForm, type_action: e.target.value })}>
              <option value="appel">📞 Appel</option>
              <option value="visite">🚗 Visite</option>
              <option value="whatsapp">💬 WhatsApp</option>
            </select>
          </div>
          <div>
            <label style={{ fontSize: '12px', color: 'var(--text-secondary)', display: 'block', marginBottom: '6px' }}>
              Résultat
            </label>
            <select value={actionForm.resultat} onChange={(e) => setActionForm({ ...actionForm, resultat: e.target.value })}>
              <option value="">Sélectionner un résultat</option>
              <option value="succes">✅ Succès</option>
              <option value="echec">❌ Échec</option>
              <option value="non_joint">📵 Non joint</option>
            </select>
          </div>
          <div>
            <label style={{ fontSize: '12px', color: 'var(--text-secondary)', display: 'block', marginBottom: '6px' }}>
              Notes
            </label>
            <textarea
              value={actionForm.notes}
              onChange={(e) => setActionForm({ ...actionForm, notes: e.target.value })}
              placeholder="Détails de l'action..."
              style={{ minHeight: '100px' }}
            />
          </div>
          <button
            className="btn btn-primary"
            onClick={handleCreateAction}
            disabled={createActionMutation.isPending || !actionForm.resultat}
            style={{ alignSelf: 'flex-end' }}
          >
            {createActionMutation.isPending ? 'Enregistrement...' : 'Enregistrer l\'action'}
          </button>
        </div>
      </div>
    </div>
  );
}

// ============ MAIN PAGE ============
export default function PDVDetailPage() {
  const { id } = useParams();
  const [activeTab, setActiveTab] = useState('infos');
  const [showEdit, setShowEdit] = useState(false);
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const { data: pdv, isLoading, error } = useQuery({
    queryKey: ['pdv', id],
    queryFn: () => pdvService.getPDV(id),
    enabled: !!id,
  });

  if (isLoading) {
    return (
      <div className="page">
        <div style={{ padding: '40px', textAlign: 'center', color: 'var(--text-secondary)' }}>Chargement...</div>
      </div>
    );
  }

  if (error || !pdv) {
    return (
      <div className="page">
        <div style={{ padding: '40px', textAlign: 'center', color: 'var(--danger)' }}>
          Erreur: PDV non trouvé
        </div>
      </div>
    );
  }

  const getMedal = (rank) => {
    if (rank === 1) return '🥇';
    if (rank === 2) return '🥈';
    if (rank === 3) return '🥉';
    return '';
  };

  const tabs = [
    { id: 'infos', label: 'ℹ️ Informations' },
    { id: 'performances', label: '📊 Performances' },
    { id: 'courbes', label: '📈 Courbes' },
    { id: 'nafama', label: '🟢 NAFAMA' },
    { id: 'pieces', label: '📎 Pièces Jointes' },
    { id: 'appels', label: '📞 Appels TC' },
    { id: 'actions', label: '🎯 Actions Terrain' },
    { id: 'historique', label: '📜 Historique du PDV' },
  ];

  return (
    <div className="page">
      {/* Header */}
      <div style={{ marginBottom: '24px' }}>
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: '16px' }}>
          <div>
            <h1 className="page-title">
              {pdv?.nom} {getMedal(pdv?.rank)}
            </h1>
            <p className="page-subtitle">
              PDV #{pdv?.numero_pdv} • {pdv?.zone} • {pdv?.type_pdv || 'Type inconnu'}
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <span className="badge" style={{ background: pdv?.statut==='ACTIF'?'rgba(0,214,143,0.15)':'rgba(255,71,87,0.15)', color: pdv?.statut==='ACTIF'?'var(--success)':'var(--danger)' }}>
              {pdv?.statut || 'ACTIF'}
            </span>
            <span className="badge" style={{ background: 'rgba(55,66,250,0.15)', color: '#74b9ff' }}>
              {pdv?.type_pdv || 'Standard'}
            </span>
            <button className="btn btn-ghost btn-sm" onClick={() => navigate('/pdvs')} style={{ marginLeft:4 }}>
              <ArrowLeft size={14}/> Retour
            </button>
            <button className="btn btn-primary btn-sm" onClick={() => setShowEdit(true)}>
              <Edit2 size={14}/> Modifier
            </button>
          </div>
        </div>

        {/* Health Score Gauge */}
        <div className="card">
          <HealthScoreGauge score={pdv?.health_score || 0} />
        </div>
      </div>

      {/* Tabs */}
      <div className="tabs-container mb-24">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            className={`tab-btn ${activeTab === tab.id ? 'active' : ''}`}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      <div>
        {activeTab === 'historique' && <TabHistorique pdv={pdv} />}
        {activeTab === 'infos' && <TabInformations pdv={pdv} />}
        {activeTab === 'performances' && <TabPerformances pdv={pdv} />}
        {activeTab === 'courbes' && <TabCourbes pdv={pdv} />}
        {activeTab === 'nafama' && <TabNafama numeroPdv={pdv?.numero_pdv} />}
        {activeTab === 'pieces' && <TabPiecesJointes pdvId={pdv?.id} numeroPdv={pdv?.numero_pdv} nomPdv={pdv?.nom} />}
        {activeTab === 'appels' && <TabAppelsTc numeroPdv={pdv?.numero_pdv} nomPdv={pdv?.nom} />}
        {activeTab === 'actions' && <TabActionsTerrain pdv={pdv} />}
      </div>

      {showEdit && pdv && (
        <EditPDVModal
          pdv={pdv}
          onClose={() => setShowEdit(false)}
          onSuccess={() => {
            queryClient.invalidateQueries(['pdv', id]);
            queryClient.invalidateQueries(['pdvs']);
          }}
        />
      )}
    </div>
  );
}

// ─── Onglet Historique du PDV ────────────────────────────────────────────────
const WORKFLOW_LABELS = {
  SUBMIT:        { label: 'Demande soumise',          icon: '📤', color: '#64748b' },
  ASSIGN_VISIT:  { label: 'Visite attribuée',         icon: '🔍', color: '#0ea5e9' },
  REASSIGN:      { label: 'Réattribution',            icon: '🔄', color: '#f59e0b' },
  DEV_VALIDATE:  { label: 'Visite validée',           icon: '✅', color: '#10b981' },
  DEV_REJECT:    { label: 'Visite rejetée',           icon: '❌', color: '#ef4444' },
  RC_APPROVE:    { label: 'Approuvé par RC',          icon: '🟢', color: '#22c55e' },
  RC_HOLD:       { label: 'Mis en attente',           icon: '⏸️', color: '#f59e0b' },
  RC_REJECT:     { label: 'Refusé par RC',            icon: '🔴', color: '#ef4444' },
  PUCE_ASSIGN:   { label: 'Puce attribuée',           icon: '📦', color: '#a78bfa' },
  PUCE_ACTIVATE: { label: 'Puce activée (terrain)',   icon: '⚡', color: '#FF6900' },
  CANCEL:        { label: 'Annulé',                   icon: '🚫', color: '#ef4444' },
};

function HistInfoRow({ label, old, nw }) {
  if (!old && !nw) return null;
  const changed = old !== nw;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 2, padding: '8px 0', borderBottom: '1px solid rgba(255,255,255,0.05)' }}>
      <div style={{ fontSize: 10, color: '#64748b', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>{label}</div>
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        {old && <span style={{ fontSize: 12, color: '#ef4444', textDecoration: changed ? 'line-through' : 'none', opacity: 0.8 }}>{old}</span>}
        {changed && old && nw && <span style={{ color: '#475569', fontSize: 10 }}>→</span>}
        {nw && <span style={{ fontSize: 13, color: changed ? '#10b981' : '#e2e8f0', fontWeight: changed ? 700 : 400 }}>{nw}</span>}
        {!old && nw && <span style={{ fontSize: 13, color: '#e2e8f0' }}>{nw}</span>}
      </div>
    </div>
  );
}

function TabHistorique({ pdv }) {
  const [history, setHistory] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [expanded, setExpanded] = React.useState(null);

  React.useEffect(() => {
    if (!pdv?.id) return;
    setLoading(true);
    import('../services/api').then(({ default: api }) => {
      api.get(`/pdvs/${pdv.id}/history`)
        .then(r => { setHistory(Array.isArray(r.data) ? r.data : []); setLoading(false); })
        .catch(() => setLoading(false));
    });
  }, [pdv?.id]);

  if (loading) return (
    <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}>⏳ Chargement de l'historique…</div>
  );

  if (history.length === 0) return (
    <div style={{ textAlign: 'center', padding: 60 }}>
      <div style={{ fontSize: 40, marginBottom: 12 }}>📜</div>
      <div style={{ fontSize: 15, color: '#64748b', fontWeight: 600 }}>Aucun historique disponible</div>
      <div style={{ fontSize: 12, color: '#475569', marginTop: 6 }}>L'historique sera créé lors de la prochaine activation via le workflow de prospection.</div>
    </div>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, padding: '4px 0' }}>
      {history.map((h, idx) => (
        <div key={h.id} style={{
          background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
          borderRadius: 14, overflow: 'hidden',
        }}>
          {/* Header événement */}
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            padding: '14px 18px', cursor: 'pointer',
            background: expanded === idx ? 'rgba(255,105,0,0.08)' : 'transparent',
            borderBottom: expanded === idx ? '1px solid rgba(255,105,0,0.2)' : 'none',
          }} onClick={() => setExpanded(expanded === idx ? null : idx)}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <div style={{
                width: 40, height: 40, borderRadius: 10, flexShrink: 0,
                background: h.event_type === 'ACTIVATION' ? 'rgba(255,105,0,0.15)' : 'rgba(34,197,94,0.12)',
                border: `2px solid ${h.event_type === 'ACTIVATION' ? '#FF6900' : '#22c55e'}`,
                display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 18,
              }}>
                {h.event_type === 'ACTIVATION' ? '🔄' : '✨'}
              </div>
              <div>
                <div style={{ fontSize: 14, fontWeight: 800, color: '#f1f5f9' }}>
                  {h.event_type === 'ACTIVATION' ? '🔄 Changement de gérant' : '✨ Première activation'}
                </div>
                <div style={{ fontSize: 11, color: '#64748b', marginTop: 2 }}>
                  {h.prospect_reference && <span style={{ color: '#FF6900', fontWeight: 700, marginRight: 8 }}>{h.prospect_reference}</span>}
                  {new Date(h.created_at).toLocaleString('fr-FR', { day: '2-digit', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' })}
                  {h.created_by && <span style={{ marginLeft: 8 }}>· par <b style={{ color: '#94a3b8' }}>{h.created_by}</b></span>}
                </div>
              </div>
            </div>
            <div style={{ color: '#475569', fontSize: 18, transition: 'transform 0.2s', transform: expanded === idx ? 'rotate(180deg)' : 'none' }}>▾</div>
          </div>

          {/* Contenu expandé */}
          {expanded === idx && (
            <div style={{ padding: '16px 18px' }}>

              {/* Infos gérant (ancien + nouveau ou juste nouveau si première activation) */}
              <div style={{ marginBottom: 20 }}>
                <div style={{ fontSize: 11, color: '#FF6900', fontWeight: 800, textTransform: 'uppercase', letterSpacing: 1, marginBottom: 10 }}>
                  👥 {h.ancien?.nom_gerant ? 'Changement de Gérant' : 'Informations du Nouveau Gérant'}
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: h.ancien?.nom_gerant ? '1fr 1fr' : '1fr', gap: 12 }}>
                  {/* Ancien gérant — seulement si disponible */}
                  {h.ancien?.nom_gerant && (
                    <div style={{ background: 'rgba(239,68,68,0.06)', border: '1px solid rgba(239,68,68,0.2)', borderRadius: 10, padding: '12px 14px' }}>
                      <div style={{ fontSize: 11, color: '#ef4444', fontWeight: 700, marginBottom: 8 }}>❌ Ancien Gérant</div>
                      <HistInfoRow label="Nom" old={null} nw={h.ancien.nom_gerant}/>
                      <HistInfoRow label="Téléphone" old={null} nw={h.ancien.telephone}/>
                      <HistInfoRow label="Zone" old={null} nw={h.ancien.zone}/>
                      <HistInfoRow label="Gestionnaire" old={null} nw={h.ancien.gestionnaire}/>
                      <HistInfoRow label="Superviseur" old={null} nw={h.ancien.superviseur}/>
                      <HistInfoRow label="Type PDV" old={null} nw={h.ancien.type_pdv}/>
                      {h.ancien.date_activation && (
                        <HistInfoRow label="Activé le" old={null} nw={new Date(h.ancien.date_activation).toLocaleDateString('fr-FR')}/>
                      )}
                    </div>
                  )}
                  {/* Nouveau gérant — toujours affiché */}
                  {h.nouveau && (
                    <div style={{ background: 'rgba(16,185,129,0.06)', border: '1px solid rgba(16,185,129,0.2)', borderRadius: 10, padding: '12px 14px' }}>
                      <div style={{ fontSize: 11, color: '#10b981', fontWeight: 700, marginBottom: 8 }}>
                        {h.ancien?.nom_gerant ? '✅ Nouveau Gérant' : '✨ Gérant activé'}
                      </div>
                      <HistInfoRow label="Nom" old={null} nw={h.nouveau.nom_gerant}/>
                      <HistInfoRow label="Téléphone" old={null} nw={h.nouveau.telephone}/>
                      <HistInfoRow label="Zone" old={null} nw={h.nouveau.zone}/>
                      <HistInfoRow label="Sous-Zone" old={null} nw={h.nouveau.sous_zone}/>
                      <HistInfoRow label="Quartier" old={null} nw={h.nouveau.quartier}/>
                      <HistInfoRow label="Gestionnaire" old={null} nw={h.nouveau.gestionnaire}/>
                      <HistInfoRow label="Superviseur" old={null} nw={h.nouveau.superviseur}/>
                      <HistInfoRow label="Téléconseillère" old={null} nw={h.nouveau.teleconseillere}/>
                      <HistInfoRow label="Développeur" old={null} nw={h.nouveau.developpeur}/>
                    </div>
                  )}
                </div>
              </div>

              {/* Timeline workflow prospection */}
              {h.workflow_steps && h.workflow_steps.length > 0 && (
                <div>
                  <div style={{ fontSize: 11, color: '#FF6900', fontWeight: 800, textTransform: 'uppercase', letterSpacing: 1, marginBottom: 12 }}>
                    ⚙️ Processus de Prospection — {h.workflow_steps.length} étapes
                  </div>
                  <div style={{ position: 'relative' }}>
                    <div style={{ position: 'absolute', left: 19, top: 20, bottom: 20, width: 2, background: 'rgba(255,255,255,0.06)', borderRadius: 1 }}/>
                    {h.workflow_steps.map((step, si) => {
                      const wl = WORKFLOW_LABELS[step.decision_type] || { label: step.decision_type, icon: '•', color: '#64748b' };
                      return (
                        <div key={si} style={{ display: 'flex', gap: 12, alignItems: 'flex-start', paddingBottom: 12, position: 'relative' }}>
                          <div style={{
                            width: 38, height: 38, borderRadius: '50%', flexShrink: 0,
                            background: '#1e293b', border: `2px solid ${wl.color}40`,
                            display: 'flex', alignItems: 'center', justifyContent: 'center',
                            fontSize: 15, zIndex: 1,
                          }}>{wl.icon}</div>
                          <div style={{
                            flex: 1, background: 'rgba(255,255,255,0.03)',
                            border: '1px solid rgba(255,255,255,0.06)',
                            borderRadius: 8, padding: '8px 12px',
                          }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 4 }}>
                              <span style={{ fontSize: 12, fontWeight: 700, color: wl.color }}>{wl.label}</span>
                              {step.date && (
                                <span style={{ fontSize: 10, color: '#475569' }}>
                                  {new Date(step.date).toLocaleString('fr-FR', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}
                                </span>
                              )}
                            </div>
                            {step.par && <div style={{ fontSize: 11, color: '#64748b', marginTop: 2 }}>par <b style={{ color: '#94a3b8' }}>{step.par}</b></div>}
                            {step.comment && (
                              <div style={{ fontSize: 11, color: '#94a3b8', fontStyle: 'italic', marginTop: 4, borderLeft: '2px solid rgba(255,105,0,0.3)', paddingLeft: 6 }}>
                                « {step.comment} »
                              </div>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Commentaire général */}
              {h.comment && (
                <div style={{ marginTop: 12, padding: '10px 14px', background: 'rgba(255,255,255,0.03)', borderRadius: 8, borderLeft: '3px solid #FF6900' }}>
                  <div style={{ fontSize: 11, color: '#FF6900', fontWeight: 700, marginBottom: 4 }}>💬 Commentaire</div>
                  <div style={{ fontSize: 12, color: '#94a3b8', fontStyle: 'italic' }}>« {h.comment} »</div>
                </div>
              )}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
