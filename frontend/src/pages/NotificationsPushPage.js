import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from 'react-query';
import {
  Bell, BellRing, Send, Users, Smartphone, CheckCircle2, XCircle,
  History, Link2, RefreshCw, AlertTriangle,
} from 'lucide-react';
import api from '../services/api';
import toast from 'react-hot-toast';
import './NotificationsPushPage.css';

const MAX_TITRE = 120;
const MAX_MESSAGE = 500;

// Audiences proposées : « tous » puis les rôles de l'application (mêmes
// identifiants que ceux renvoyés par l'API /auth).
const AUDIENCES = [
  { value: 'tous',           label: 'Tous les utilisateurs' },
  { value: 'superviseur',    label: 'Superviseurs' },
  { value: 'developpeur',    label: 'Développeurs' },
  { value: 'commercial',     label: 'Commerciaux' },
  { value: 'teleconseillere', label: 'Téléconseillères' },
  { value: 'gestionnaire',   label: 'Gestionnaires' },
  { value: 'manager',        label: 'Managers' },
  { value: 'rc',             label: 'Responsables commerciaux (RC)' },
  { value: 'conformite',     label: 'Conformité' },
  { value: 'admin',          label: 'Administrateurs' },
];

const audienceLabel = (valeur) => {
  const trouvee = AUDIENCES.find((a) => a.value === valeur);
  if (trouvee) return trouvee.label;
  if (!valeur) return 'Tous les utilisateurs';
  return valeur.charAt(0).toUpperCase() + valeur.slice(1);
};

const formatDate = (iso) => {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('fr-FR', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  });
};

const pluriel = (n, mot) => `${n} ${mot}${n > 1 ? 's' : ''}`;

export default function NotificationsPushPage({ standalone = false }) {
  const queryClient = useQueryClient();
  const [titre, setTitre] = useState('');
  const [message, setMessage] = useState('');
  const [audience, setAudience] = useState('tous');
  const [lien, setLien] = useState('');
  const [dernierEnvoi, setDernierEnvoi] = useState(null);

  const {
    data: historiqueDonnees, isLoading, isError, error, refetch, isFetching,
  } = useQuery(
    'push-broadcast-historique',
    () => api.get('/push/broadcast/historique', { params: { limit: 20 } })
      .then((reponse) => reponse.data),
    { staleTime: 30000, retry: false }
  );

  const envoi = useMutation(
    (charge) => api.post('/push/broadcast', charge).then((reponse) => reponse.data),
    {
      onSuccess: (data, variables) => {
        setDernierEnvoi({ ...data, audience: variables?.audience || audience });
        if (data.destinataires > 0) {
          toast.success(
            `Notification envoyée : ${pluriel(data.destinataires, 'destinataire')}, `
            + `${pluriel(data.envoyes, 'appareil')} touché${data.envoyes > 1 ? 's' : ''}.`
          );
        } else {
          toast('Aucun utilisateur actif dans cette audience.', { icon: 'ℹ️' });
        }
        queryClient.invalidateQueries('push-broadcast-historique');
      },
      onError: (erreur) => {
        const detail = erreur?.response?.data?.detail;
        toast.error(
          typeof detail === 'string' && detail
            ? detail
            : "L'envoi a échoué. Vérifiez votre connexion et réessayez."
        );
      },
    }
  );

  const historique = Array.isArray(historiqueDonnees)
    ? historiqueDonnees
    : (historiqueDonnees?.historique || []);

  const erreurHistorique = error?.response?.data?.detail || error?.message;
  const historiqueRefuse = error?.response?.status === 403;

  const titrePropre = titre.trim();
  const messagePropre = message.trim();

  const handleEnvoyer = () => {
    if (!titrePropre || !messagePropre) {
      toast.error('Renseignez un titre et un message avant d’envoyer.');
      return;
    }
    if (titrePropre.length > MAX_TITRE) {
      toast.error(`Le titre ne doit pas dépasser ${MAX_TITRE} caractères.`);
      return;
    }
    if (messagePropre.length > MAX_MESSAGE) {
      toast.error(`Le message ne doit pas dépasser ${MAX_MESSAGE} caractères.`);
      return;
    }

    const cible = audienceLabel(audience);
    const confirmation = window.confirm(
      `Envoyer cette notification à : ${cible} ?\n\n`
      + `${titrePropre}\n${messagePropre}`
    );
    if (!confirmation) return;

    setDernierEnvoi(null);
    envoi.mutate({
      titre: titrePropre,
      message: messagePropre,
      audience,
      url: lien.trim() || undefined,
    });
  };

  const resultats = dernierEnvoi ? [
    { key: 'destinataires', label: 'Destinataires', value: dernierEnvoi.destinataires, color: '#4a9eff', icon: Users },
    { key: 'appareils',     label: 'Appareils',      value: dernierEnvoi.appareils,     color: '#a855f7', icon: Smartphone },
    { key: 'envoyes',       label: 'Envoyés',        value: dernierEnvoi.envoyes,       color: '#00d68f', icon: CheckCircle2 },
    { key: 'echecs',        label: 'Échecs',         value: dernierEnvoi.echecs,        color: '#ff4757', icon: XCircle },
  ] : [];

  return (
    <div className={`np-root${standalone ? ' np-standalone' : ''}`}>
      <header className="np-header">
        <div>
          <h1 className="np-title">Notifications push</h1>
          <p className="np-subtitle">
            Écrivez un message, choisissez qui doit le recevoir : il s’affiche
            sur les téléphones abonnés et reste disponible dans la cloche de
            l’application.
          </p>
        </div>
        <div className="np-header-badge">
          <BellRing size={15} aria-hidden="true" />
          Diffusion admin
        </div>
      </header>

      <div className="np-grid">
        {/* ── Formulaire ─────────────────────────────────────────────────── */}
        <section className="np-card np-card-form">
          <div className="np-field">
            <div className="np-label-row">
              <label htmlFor="np-titre">Titre</label>
              <span className="np-compteur">{titre.length}/{MAX_TITRE}</span>
            </div>
            <input
              id="np-titre"
              type="text"
              className="np-input"
              value={titre}
              maxLength={MAX_TITRE}
              onChange={(e) => setTitre(e.target.value)}
              placeholder="Ex. : Réunion de zone demain à 9 h"
              autoComplete="off"
            />
          </div>

          <div className="np-field">
            <div className="np-label-row">
              <label htmlFor="np-message">Message</label>
              <span className={`np-compteur${message.length >= MAX_MESSAGE ? ' np-compteur-max' : ''}`}>
                {message.length}/{MAX_MESSAGE}
              </span>
            </div>
            <textarea
              id="np-message"
              className="np-textarea"
              value={message}
              maxLength={MAX_MESSAGE}
              onChange={(e) => setMessage(e.target.value)}
              placeholder="Le texte que verront les destinataires sur leur téléphone…"
              rows={5}
            />
          </div>

          <div className="np-field">
            <div className="np-label-row">
              <label htmlFor="np-audience">Audience</label>
            </div>
            <select
              id="np-audience"
              className="np-select"
              value={audience}
              onChange={(e) => setAudience(e.target.value)}
            >
              {AUDIENCES.map((a) => (
                <option key={a.value} value={a.value}>{a.label}</option>
              ))}
            </select>
            <p className="np-hint">
              Seuls les comptes actifs reçoivent la notification. Chaque
              destinataire la retrouve aussi dans la cloche de l’application.
            </p>
          </div>

          <div className="np-field">
            <div className="np-label-row">
              <label htmlFor="np-lien">Lien au clic <span className="np-optionnel">(optionnel)</span></label>
            </div>
            <div className="np-input-icone">
              <Link2 size={15} aria-hidden="true" />
              <input
                id="np-lien"
                type="text"
                className="np-input"
                value={lien}
                onChange={(e) => setLien(e.target.value)}
                placeholder="/m/accueil"
                autoComplete="off"
              />
            </div>
            <p className="np-hint">Écran ouvert quand l’utilisateur touche la notification.</p>
          </div>

          <button
            type="button"
            className="btn btn-primary np-send"
            onClick={handleEnvoyer}
            disabled={envoi.isLoading}
          >
            <Send size={16} aria-hidden="true" />
            {envoi.isLoading ? 'Envoi en cours…' : '📤 Envoyer à tous'}
          </button>

          {dernierEnvoi && (
            <div className="np-result" role="status" aria-live="polite">
              <div className="np-result-head">
                <CheckCircle2 size={16} aria-hidden="true" />
                <strong>Diffusion enregistrée</strong>
                <span className="np-result-cible">{audienceLabel(dernierEnvoi.audience || audience)}</span>
              </div>
              <div className="np-result-grid">
                {resultats.map((r) => {
                  const Icone = r.icon;
                  return (
                    <div className="np-result-item" key={r.key}>
                      <span className="np-result-label">
                        <Icone size={13} aria-hidden="true" style={{ color: r.color }} />
                        {r.label}
                      </span>
                      <span className="np-result-value" style={{ color: r.color }}>{r.value}</span>
                    </div>
                  );
                })}
              </div>
              {dernierEnvoi.appareils === 0 ? (
                <p className="np-result-note">
                  <AlertTriangle size={13} aria-hidden="true" />
                  Aucun appareil abonné : la notification est bien dans la cloche,
                  mais aucun push n’a pu être délivré.
                </p>
              ) : dernierEnvoi.echecs > 0 ? (
                <p className="np-result-note">
                  <AlertTriangle size={13} aria-hidden="true" />
                  {pluriel(dernierEnvoi.echecs, 'appareil')} n’a pas pu être joint
                  (abonnement expiré ou réseau) ; les autres ont reçu le message.
                </p>
              ) : null}
            </div>
          )}
        </section>

        {/* ── Aperçu temps réel ─────────────────────────────────────────── */}
        <aside className="np-card np-card-apercu">
          <div className="np-apercu-titre">
            <Bell size={15} aria-hidden="true" />
            Aperçu
          </div>

          <div className="np-phone" aria-label="Aperçu de la notification">
            <div className="np-phone-top">
              <span className="np-phone-app">
                <span className="np-phone-logo"><Bell size={12} aria-hidden="true" /></span>
                Farouk Manager
              </span>
              <span className="np-phone-heure">maintenant</span>
            </div>

            <div className="np-phone-notif">
              <div className="np-phone-icone"><BellRing size={20} aria-hidden="true" /></div>
              <div className="np-phone-contenu">
                <div className={`np-phone-titre${titrePropre ? '' : ' np-phone-vide'}`}>
                  {titrePropre || 'Titre de la notification'}
                </div>
                <div className={`np-phone-message${messagePropre ? '' : ' np-phone-vide'}`}>
                  {messagePropre || 'Votre message apparaîtra ici, sur l’écran de verrouillage des appareils abonnés.'}
                </div>
              </div>
            </div>

            <div className="np-phone-lien">
              <Link2 size={11} aria-hidden="true" />
              {lien.trim() || '/m/accueil'}
            </div>
          </div>

          <p className="np-apercu-note">
            C’est un aperçu : le rendu exact dépend du téléphone et du navigateur.
          </p>
        </aside>
      </div>

      {/* ── Historique ───────────────────────────────────────────────────── */}
      <section className="np-card np-card-historique">
        <div className="np-historique-head">
          <div className="np-historique-titre">
            <History size={16} aria-hidden="true" />
            Derniers envois
          </div>
          <button
            type="button"
            className="np-refresh"
            onClick={() => refetch()}
            disabled={isFetching}
            title="Actualiser l’historique"
          >
            <RefreshCw size={13} aria-hidden="true" className={isFetching ? 'np-spin' : ''} />
            Actualiser
          </button>
        </div>

        {isLoading ? (
          <div className="np-historique-etat">Chargement de l’historique…</div>
        ) : isError ? (
          <div className="np-historique-etat np-historique-erreur">
            {historiqueRefuse
              ? 'Accès réservé à l’administrateur.'
              : (erreurHistorique || 'Impossible de charger l’historique.')}
          </div>
        ) : historique.length === 0 ? (
          <div className="np-historique-etat">
            Aucun envoi pour le moment. Votre première diffusion apparaîtra ici.
          </div>
        ) : (
          <ul className="np-historique-liste">
            {historique.map((entree, index) => (
              <li className="np-historique-item" key={`${entree.date || 'sans-date'}-${index}`}>
                <div className="np-historique-icone"><Bell size={14} aria-hidden="true" /></div>
                <div className="np-historique-corps">
                  <div className="np-historique-ligne1">
                    <span className="np-historique-nom">{entree.titre}</span>
                    <span className="np-historique-date">{formatDate(entree.date)}</span>
                  </div>
                  <div className="np-historique-message">{entree.message}</div>
                  <div className="np-historique-meta">
                    <span className="np-tag np-tag-audience">
                      {audienceLabel(entree.audience)}
                    </span>
                    <span className="np-tag">
                      <Users size={11} aria-hidden="true" />
                      {pluriel(entree.destinataires || 0, 'destinataire')}
                    </span>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
