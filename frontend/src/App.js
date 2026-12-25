import React, { useEffect } from 'react';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import useAuthStore, { MENU_ROUTES, DEFAULT_MENUS } from './store/authStore';
import useNotifStore from './store/notifStore';
import NotificationCenter from './components/common/NotificationCenter';

// Pages
import LoginPage from './pages/LoginPage';
import DashboardPage from './pages/DashboardPage';
import WeeklyDashboardPage from './pages/WeeklyDashboardPage';
import PDVsPage from './pages/PDVsPage';
import PDVDetailPage from './pages/PDVDetailPage';
import AlertsPage from './pages/AlertsPage';
import AnalyticsPage from './pages/AnalyticsPage';
import RecoveryPage from './pages/RecoveryPage';
import ReportsPage from './pages/ReportsPage';
import SettingsPage from './pages/SettingsPage';
import SuperviseurPage from './pages/SuperviseurPage';
import ImportPage from './pages/ImportPage';
import IAPage from './pages/IAPage';
import WhatIfPage from './pages/WhatIfPage';
import AccueilPage from './pages/AccueilPage';
import AccueilTCPage from './pages/AccueilTCPage';
import SuiviTCPage from './pages/SuiviTCPage';
import MissionsAppelsPage from './pages/MissionsAppelsPage';
import MesAppelsPage from './pages/MesAppelsPage';
import EvalSuperveursPage from './pages/EvalSuperveursPage';
import KaabuDashboardPage from './pages/KaabuDashboardPage';
import KaabuMensuelPage from './pages/KaabuMensuelPage';
import ChallengePage from './pages/ChallengePage';
import AnalysePerformancePage from './pages/AnalysePerformancePage';
import SuiviFormationPage from './pages/SuiviFormationPage';
import ActivationsPage from './pages/ActivationsPage';
import MobileApp from './mobile/MobileApp';
import CartePage from './pages/CartePage';
import RecoveryListePage from './pages/RecoveryListePage';
import OMyDashboardPage from './pages/OMyDashboardPage';
import OMyWeeklyDashboardPage from './pages/OMyWeeklyDashboardPage';
import NafamaDashboardPage from './pages/NafamaDashboardPage';
import NafamaWeeklyDashboardPage from './pages/NafamaWeeklyDashboardPage';
import GestionReseauPage from './pages/GestionReseauPage';
import ProspectionPage from './pages/ProspectionPage';
import ProspectionEnergiaPage from './pages/ProspectionEnergiaPage';
import ReclamationsPage from './pages/ReclamationsPage';
import IndicatorsPage from './pages/IndicatorsPage';
import CommissionsPage from './pages/CommissionsPage';
import EvaluationsPage from './pages/EvaluationsPage';
import ActiviteConnexionsPage from './pages/ActiviteConnexionsPage';
import NotificationsPushPage from './pages/NotificationsPushPage';
import RapportsVisitePage from './pages/RapportsVisitePage';
import ComptabilitePage from './pages/ComptabilitePage';

// Layout
import Layout from './components/layout/Layout';

// ── Redirection selon le rôle ─────────────────────────────────────────────────
const AccueilOrTCRedirect = () => {
  const user = useAuthStore((state) => state.user);
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  if (role === 'teleconseillere') return <Navigate to="/accueil-tc" replace />;
  return <AccueilPage />;
};

const RoleRedirect = () => {
  const user = useAuthStore((state) => state.user);
  const role = (user?.role || '').toLowerCase().replace('userrole.', '');
  if (role === 'developpeur') return <Navigate to="/prospection" replace />;
  if (role === 'commercial') return <Navigate to="/prospection" replace />;
  if (role === 'teleconseillere') return <Navigate to="/accueil-tc" replace />;
  return <Navigate to="/accueil" replace />;
};

// ── Route protégée par authentification ──────────────────────────────────────
const ProtectedRoute = ({ children }) => {
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const hasHydrated     = useAuthStore((state) => state._hasHydrated);
  const loadPermissions = useAuthStore((state) => state.loadPermissions);
  const refreshToken    = useAuthStore((state) => state.refreshToken);
  const permissions     = useAuthStore((state) => state.permissions);

  // Au démarrage : refresh token puis charger permissions
  useEffect(() => {
    if (!isAuthenticated) return;
    const init = async () => {
      // 1. Rafraîchir le token (renouvelle pour 30j supplémentaires)
      await refreshToken();
      // 2. Charger les vraies permissions depuis le serveur
      await loadPermissions();
    };
    init();
  }, [isAuthenticated]); // eslint-disable-line

  // Refresh token automatique toutes les 6 heures (évite expiration en prod)
  useEffect(() => {
    if (!isAuthenticated) return;
    const interval = setInterval(() => {
      refreshToken();
    }, 6 * 60 * 60 * 1000); // toutes les 6h
    return () => clearInterval(interval);
  }, [isAuthenticated, refreshToken]);

  if (!hasHydrated) {
    return <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh', background: '#0f172a', color: '#fff', fontSize: '18px' }}>Chargement...</div>;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }

  return children;
};

// ── Route protégée par menu ───────────────────────────────────────────────────
const MenuRoute = ({ menuId, children }) => {
  const canAccess   = useAuthStore((state) => state.canAccess);
  const user        = useAuthStore((state) => state.user);
  const permissions = useAuthStore((state) => state.permissions);
  const location    = useLocation();

  const role = (user?.role || '').toLowerCase().replace('userrole.', '');

  // Admin : accès total
  if (role === 'admin') return children;

  // Attendre que les permissions soient chargées
  if (!permissions) {
    return <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh', background: '#0f172a', color: '#fff', fontSize: '18px' }}>Vérification des droits...</div>;
  }

  // Vérifier l'accès
  if (!canAccess(menuId)) {
    return <Navigate to="/accueil" replace state={{ blocked: true, from: location.pathname }} />;
  }

  return children;
};

function App() {
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const { fetchNotifications, reset: resetNotifs } = useNotifStore();

  // Keep-alive: ping backend toutes les 10 min pour eviter le cold start
  useEffect(() => {
    const ping = () => fetch(`${(process.env.REACT_APP_API_BASE_URL || "/api").replace(/\/api$/, '')}/health`).catch(() => {});
    ping();
    const interval = setInterval(ping, 10 * 60 * 1000);
    return () => clearInterval(interval);
  }, []);

  // Polling notifications toutes les 15 secondes (bon compromis réactivité/performance)
  useEffect(() => {
    if (!isAuthenticated) { resetNotifs(); return; }
    fetchNotifications(); // fetch immédiat à la connexion
    const interval = setInterval(fetchNotifications, 15 * 1000);
    return () => clearInterval(interval);
  }, [isAuthenticated, fetchNotifications, resetNotifs]);

  // ── PWA mobile : rediriger les téléphones vers /m (sauf si « version bureau » choisi) ──
  useEffect(() => {
    try {
      const isMobile = /Android|iPhone|iPad|iPod|Mobile|Opera Mini/i.test(navigator.userAgent);
      const forceDesktop = localStorage.getItem('fm_force_desktop') === '1';
      const p = window.location.pathname;
      if (isMobile && !forceDesktop && (p === '/' || p === '/login' || p === '/accueil')) {
        window.location.replace('/m');
      }
    } catch (e) { /* ignore */ }
  }, []);

  return (
    <Routes>
      {/* Public Routes */}
      <Route path="/login" element={<LoginPage />} />

      {/* Application mobile (PWA) */}
      <Route path="/m/*" element={<MobileApp />} />

      {/* Protected Routes */}
      <Route
        path="/*"
        element={
          <ProtectedRoute>
            <Layout>
              <NotificationCenter />
              <Routes>
                {/* ── Routes libres (toujours accessibles) ── */}
                <Route path="/accueil" element={<AccueilOrTCRedirect />} />
                <Route path="/accueil-tc" element={<AccueilTCPage />} />
                <Route path="/kaabu/dashboard" element={<KaabuMensuelPage />} />
                <Route path="/kaabu/dashboard/weekly" element={<KaabuDashboardPage />} />
                <Route path="/suivi-tc" element={<MenuRoute menuId="suivi_tc"><SuiviTCPage /></MenuRoute>} />
                <Route path="/missions-appels" element={<MenuRoute menuId="missions_appels"><MissionsAppelsPage /></MenuRoute>} />
                <Route path="/mes-appels" element={<MesAppelsPage />} />
                <Route path="/evaluations/superviseurs" element={<EvalSuperveursPage />} />
                <Route path="/challenge" element={<MenuRoute menuId="challenge"><ChallengePage /></MenuRoute>} />
                <Route path="/analyse-performance" element={<MenuRoute menuId="analyse_perf"><AnalysePerformancePage /></MenuRoute>} />
                <Route path="/suivi-formation" element={<MenuRoute menuId="formations"><SuiviFormationPage /></MenuRoute>} />
                <Route path="/activations" element={<MenuRoute menuId="activations"><ActivationsPage /></MenuRoute>} />
                <Route path="/omy/dashboard" element={<OMyDashboardPage />} />
                <Route path="/omy/dashboard/weekly" element={<OMyWeeklyDashboardPage />} />
                <Route path="/nafama/dashboard" element={<NafamaDashboardPage />} />
                <Route path="/nafama/dashboard/weekly" element={<NafamaWeeklyDashboardPage />} />
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/dashboard/weekly" element={<WeeklyDashboardPage />} />

                {/* ── Routes protégées par menu ── */}
                <Route path="/pdvs" element={<MenuRoute menuId="pdvs"><PDVsPage /></MenuRoute>} />
                <Route path="/comptabilite" element={<MenuRoute menuId="comptabilite"><ComptabilitePage /></MenuRoute>} />
                <Route path="/pdvs/:id" element={<MenuRoute menuId="pdvs"><PDVDetailPage /></MenuRoute>} />
                <Route path="/prospection" element={<MenuRoute menuId="prospection"><ProspectionPage /></MenuRoute>} />
                <Route path="/prospection-energia" element={<MenuRoute menuId="prospection_energia"><ProspectionEnergiaPage /></MenuRoute>} />
                <Route path="/reclamations" element={<MenuRoute menuId="reclamations"><ReclamationsPage /></MenuRoute>} />
                <Route path="/evaluations" element={<MenuRoute menuId="evaluations"><EvaluationsPage /></MenuRoute>} />
                <Route path="/alerts" element={<MenuRoute menuId="alerts"><AlertsPage /></MenuRoute>} />
                <Route path="/indicateurs" element={<MenuRoute menuId="indicateurs"><IndicatorsPage /></MenuRoute>} />
                <Route path="/commissions" element={<MenuRoute menuId="commissions"><CommissionsPage /></MenuRoute>} />
                <Route path="/reseau" element={<MenuRoute menuId="reseau"><GestionReseauPage /></MenuRoute>} />
                <Route path="/ia" element={<MenuRoute menuId="ia"><IAPage /></MenuRoute>} />
                <Route path="/ia/whatif" element={<MenuRoute menuId="ia"><WhatIfPage /></MenuRoute>} />
                <Route path="/carte" element={<MenuRoute menuId="carte"><CartePage /></MenuRoute>} />
                <Route path="/recovery" element={<MenuRoute menuId="recovery"><RecoveryPage /></MenuRoute>} />
                <Route path="/recovery/liste" element={<MenuRoute menuId="recovery"><RecoveryListePage /></MenuRoute>} />
                <Route path="/reports" element={<MenuRoute menuId="reports"><ReportsPage /></MenuRoute>} />
                <Route path="/import" element={<MenuRoute menuId="import"><ImportPage /></MenuRoute>} />
                <Route path="/settings" element={<MenuRoute menuId="settings"><SettingsPage /></MenuRoute>} />
                <Route path="/settings/activite" element={<MenuRoute menuId="settings"><ActiviteConnexionsPage /></MenuRoute>} />
                <Route path="/settings/notifications-push" element={<MenuRoute menuId="settings"><NotificationsPushPage standalone /></MenuRoute>} />
                <Route path="/settings/rapports-visite" element={<MenuRoute menuId="settings"><RapportsVisitePage /></MenuRoute>} />
                <Route path="/analytics" element={<MenuRoute menuId="reports"><AnalyticsPage /></MenuRoute>} />
                <Route path="/superviseurs" element={<MenuRoute menuId="settings"><SuperviseurPage /></MenuRoute>} />

                <Route path="/" element={<RoleRedirect />} />
              </Routes>
            </Layout>
          </ProtectedRoute>
        }
      />

      {/* Catch all */}
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  );
}

export default App;
