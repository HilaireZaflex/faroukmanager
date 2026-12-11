import React, { useCallback, useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from 'react-query';
import toast from 'react-hot-toast';
import api from '../../services/api';
import { fmtDateHeure } from '../format';

/**
 * Rapport de visite d'un PDV — overlay plein écran réutilisable.
 *
 * Utilisé par les écrans mobiles « Urgence » (PDV en baisse, type URGENCE)
 * et « Alertes » (PDV inactifs, type INACTIF). Le superviseur saisit un
 * commentaire, prend la position GPS du téléphone, enregistre le rapport
 * côté serveur et consulte les rapports déjà saisis pour ce PDV.
 *
 * Props :
 *   pdv     : objet PDV ({ id } ou { pdv_id }, nom, numero_pdv…)
 *   type    : 'URGENCE' | 'INACTIF' | 'AUTRE'
 *   onClose : fermeture de l'overlay
 */

const MODE_LABEL = {
  URGENCE: 'PDV en baisse',
  INACTIF: 'PDV inactif',
  AUTRE: 'Visite de terrain',
};

const coord = (v) => (v === null || v === undefined || isNaN(Number(v)) ? null : Number(v).toFixed(6));

const badgeType = (t) => {
  const v = (t || 'AUTRE').toUpperCase();
  if (v === 'URGENCE') return 'red';
  if (v === 'INACTIF') return 'amber';
  return '';
};

export default function RapportVisite({ pdv, type = 'AUTRE', onClose }) {
  const qc = useQueryClient();
  const pdvId = pdv?.id ?? pdv?.pdv_id ?? null;
  const nomPdv = pdv?.nom || (pdv?.numero_pdv ? `PDV ${pdv.numero_pdv}` : 'PDV');
  const typeVisite = (type || 'AUTRE').toUpperCase();

  const [commentaire, setCommentaire] = useState('');
  const [gps, setGps] = useState(null); // { latitude, longitude, precision }
  const [gpsErreur, setGpsErreur] = useState(null);
  const [gpsLoading, setGpsLoading] = useState(false);
  const [erreur, setErreur] = useState(null);

  // Historique des visites du PDV.
  const { data, isLoading, isError } = useQuery(
    ['pdv-visites', pdvId],
    () => api.get('/visites-pdv', { params: { pdv_id: pdvId } }).then(r => r.data),
    { enabled: !!pdvId, staleTime: 15000, retry: 1 }
  );
  const visites = data?.visites || [];

  // Fermeture au clavier (accessibilité).
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape' && onClose) onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  /** Position GPS du téléphone (haute précision). */
  const prendrePosition = useCallback(() => {
    setGpsErreur(null);
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      setGpsErreur("La géolocalisation n'est pas disponible sur cet appareil.");
      return;
    }
    setGpsLoading(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setGps({
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          precision: Number.isFinite(pos.coords.accuracy) ? Math.round(pos.coords.accuracy) : null,
        });
        setGpsLoading(false);
        toast.success('Position enregistrée 📍');
      },
      (err) => {
        const message = err && err.code === 1
          ? "Localisation refusée. Autorisez l'accès à la position dans les réglages du navigateur, puis réessayez."
          : err && err.code === 3
            ? 'Délai dépassé : position introuvable. Réessayez en extérieur.'
            : 'Position GPS indisponible. Vérifiez que la localisation du téléphone est activée.';
        setGpsErreur(message);
        setGpsLoading(false);
        toast.error('Position GPS indisponible');
      },
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 }
    );
  }, []);

  const enregistrer = useMutation(
    () => {
      if (!pdvId) throw new Error('PDV introuvable.');
      const texte = commentaire.trim();
      if (!texte && !gps) {
        throw new Error('Saisissez un commentaire ou prenez votre position GPS.');
      }
      const corps = { pdv_id: pdvId, type: typeVisite, commentaire: texte };
      if (gps) {
        corps.latitude = gps.latitude;
        corps.longitude = gps.longitude;
      }
      return api.post('/visites-pdv', corps).then(r => r.data);
    },
    {
      onSuccess: () => {
        toast.success('Rapport de visite enregistré ✅');
        qc.invalidateQueries(['pdv-visites', pdvId]);
        setCommentaire(''); setGps(null); setGpsErreur(null); setErreur(null);
        if (onClose) onClose();
      },
      onError: (e) => {
        const message = e?.response?.data?.detail || e?.message || 'Enregistrement impossible';
        setErreur(typeof message === 'string' ? message : 'Enregistrement impossible');
        toast.error('Enregistrement impossible');
      },
    }
  );

  const soumettre = (e) => {
    e.preventDefault();
    setErreur(null);
    enregistrer.mutate();
  };

  const libelleGps = gps
    ? `${coord(gps.latitude)}, ${coord(gps.longitude)}`
    : null;

  return (
    <div
      className="m-drawer-overlay"
      onClick={onClose}
      style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'center', overflowY: 'auto' }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Rapport de visite — ${nomPdv}`}
        className="m-card"
        onClick={(e) => e.stopPropagation()}
        style={{
          width: '100%', maxWidth: 640, margin: 0, maxHeight: '92vh', overflowY: 'auto',
          borderRadius: '18px 18px 0 0', background: '#15152a',
          border: '1px solid var(--fm-border)',
          padding: '16px 14px calc(env(safe-area-inset-bottom, 0px) + 18px)',
          boxSizing: 'border-box',
        }}
      >
        {/* En-tête */}
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 15.5, fontWeight: 900, color: '#fff', lineHeight: 1.25 }}>
              Rapport de visite — {nomPdv}
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--fm-muted)', marginTop: 3 }}>
              {pdv?.numero_pdv ? `N° ${pdv.numero_pdv} · ` : ''}{MODE_LABEL[typeVisite] || MODE_LABEL.AUTRE}
            </div>
          </div>
          <button type="button" className="m-icon-btn" onClick={onClose} aria-label="Fermer">✕</button>
        </div>

        <form onSubmit={soumettre} style={{ marginTop: 14 }}>
          {/* Commentaire */}
          <div className="m-field">
            <label htmlFor="visite-commentaire">Commentaire de visite</label>
            <textarea
              id="visite-commentaire"
              className="m-textarea"
              placeholder="Ce que vous avez constaté sur place : stock, affichage, gérant, réseau…"
              value={commentaire}
              maxLength={2000}
              onChange={(e) => setCommentaire(e.target.value)}
              disabled={enregistrer.isLoading}
            />
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginTop: 5 }}>
              <span style={{ fontSize: 10.5, color: 'var(--fm-muted)' }}>
                {gps ? 'Facultatif : la position GPS est fournie.' : 'Obligatoire si vous ne prenez pas la position GPS.'}
              </span>
              <span style={{ fontSize: 10.5, color: 'var(--fm-muted)', flexShrink: 0 }}>
                {commentaire.length} / 2000
              </span>
            </div>
          </div>

          {/* Géolocalisation */}
          <button
            type="button"
            className="m-btn secondary"
            onClick={prendrePosition}
            disabled={gpsLoading || enregistrer.isLoading}
            style={{ marginBottom: 10 }}
          >
            {gpsLoading ? '📡 Localisation en cours…' : '📍 Prendre ma position'}
          </button>

          {gps && !gpsErreur && (
            <div className="m-note ok">
              📍 Position : <b>{libelleGps}</b>
              {gps.precision != null ? ` · précision ±${gps.precision} m` : ''}
            </div>
          )}
          {gpsErreur && <div className="m-note err">⚠️ {gpsErreur}</div>}
          {erreur && <div className="m-erreur">{erreur}</div>}

          <div style={{ display: 'flex', gap: 8, marginTop: 6 }}>
            <button
              type="button"
              className="m-btn secondary"
              onClick={onClose}
              style={{ flex: 1 }}
              disabled={enregistrer.isLoading}
            >
              Annuler
            </button>
            <button
              type="submit"
              className="m-btn"
              style={{ flex: 1.4 }}
              disabled={enregistrer.isLoading || !pdvId}
            >
              {enregistrer.isLoading ? '⏳ Enregistrement…' : '✅ Enregistrer'}
            </button>
          </div>
        </form>

        {/* Visites existantes */}
        <div style={{ marginTop: 18, borderTop: '1px solid var(--fm-border)', paddingTop: 12 }}>
          <div className="m-section-title" style={{ marginBottom: 6 }}>
            Visites déjà enregistrées{!isLoading && !isError ? ` (${visites.length})` : ''}
          </div>

          {isLoading && <div className="m-empty" style={{ padding: '14px 4px' }}>Chargement des visites…</div>}
          {isError && (
            <div className="m-note err" style={{ marginBottom: 0 }}>
              Historique indisponible. Vérifiez votre connexion.
            </div>
          )}
          {!isLoading && !isError && visites.length === 0 && (
            <div className="m-empty" style={{ padding: '14px 4px' }}>
              Aucun rapport de visite pour ce PDV.
            </div>
          )}

          {visites.map((v) => {
            const lat = coord(v.latitude);
            const lng = coord(v.longitude);
            return (
              <div
                key={v.id}
                style={{
                  border: '1px solid var(--fm-border)', background: 'rgba(255,255,255,0.03)',
                  borderRadius: 12, padding: '10px 12px', marginBottom: 8,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span style={{ fontSize: 12.5, fontWeight: 900, color: '#fff', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {v.auteur || '—'}
                  </span>
                  <span className={'m-badge ' + badgeType(v.type)}>{v.type_libelle || v.type || 'AUTRE'}</span>
                  <span style={{ marginLeft: 'auto', fontSize: 10.5, color: 'var(--fm-muted)', flexShrink: 0 }}>
                    {fmtDateHeure(v.created_at)}
                  </span>
                </div>
                {v.commentaire ? (
                  <div style={{ marginTop: 6, fontSize: 12.5, color: 'var(--fm-text)', lineHeight: 1.5, whiteSpace: 'pre-wrap' }}>
                    {v.commentaire}
                  </div>
                ) : null}
                {lat && lng ? (
                  <div style={{ marginTop: 6, fontSize: 11, color: 'var(--fm-muted)' }}>
                    📍 {lat}, {lng}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
