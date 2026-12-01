import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { useEffect, useState } from 'react';
import Cookies from 'js-cookie';
import ErrorBoundary from './components/common/ErrorBoundary';
import Header from './components/common/Header';
import Sidebar from './components/common/Sidebar';
import Dashboard from './pages/Dashboard';
import Calls from './pages/Calls';
import Campaigns from './pages/Campaigns';
import MobileNumbers from './pages/MobileNumbers';
import CallHistory from './pages/CallHistory';
import CRMFields from './pages/CRMFields';
import SIPStatus from './pages/SIPStatus';
import IncomingCalls from './pages/IncomingCalls';
import BotManagement from './pages/Final_UIBOTMAnagement';
import AgentPanel from './pages/AgentPanel';
import AgentTestCall from './pages/AgentTestCall';
import ProtectedRoute from './components/common/ProtectedRoute';
import RoutesPage from './pages/Routes';
import VendorConfiguration from './pages/VendorConfiguration';
import VendorCall from './pages/VendorCall';
import TenantProviderSettings from './pages/TenantProviderSettings';
import KnowledgeChatbot from './pages/KnowledgeChatbot';
import NotificationsPage from './pages/Notifications';
import SmsReports from './pages/SmsReports';
import WsHealth from './pages/WsHealth';
import ChatbotReports from './pages/ChatbotReports';
import { useThemeMode } from './context/ThemeContext';
import { useTimezone } from './context/TimezoneContext';
import { useAuth } from './context/AuthContext';
import api from './services/api';
import { ChatbotFloatingWidget } from './features/chatbot';
import { SipIntegrationApp } from './features/sip-integration';

function App() {
  const { mode } = useThemeMode();
  const { setUserIdentity, userIdentity } = useAuth();
  useTimezone();

  const [sidebarOpen, setSidebarOpen] = useState(() => {
    const saved = localStorage.getItem('sidebarOpen');
    return saved === null ? true : saved === 'true';
  });

  // ✅ NEW: auth loading state
  const [authLoading, setAuthLoading] = useState(true);

  const primeToken = async () => {
    try {
      const response = await api.post('/api/v1/auth/prime-token');
      const data = response?.data || {};
      if (data.tenant_id || data.user_id || data.user_email || data.module_id || data.active !== undefined) {
        setUserIdentity({
          tenantId: data.tenant_id || '',
          userId: data.user_id || '',
          userEmail: data.user_email || '',
          moduleId: data.module_id || '',
          active: data.active ?? null,
          callingFeature: (data.calling_feature || data.callingFeature || '').toString(),
        });
      } else {
        setUserIdentity(null);
      }
    } catch (err) {
      console.error('Prime token failed', err);
      setUserIdentity(null);
    }
  };

  useEffect(() => {
    localStorage.setItem('sidebarOpen', String(sidebarOpen));
  }, [sidebarOpen]);

  useEffect(() => {
    let redirected = false;
    const redirectToLogin = () => {
      if (redirected) return;
      redirected = true;
      window.location.href = `${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`;
    };

    const handleAuthLogout = () => {
      Cookies.remove('user_access_token');
      Cookies.remove('user_refresh_token');
      redirectToLogin();
    };

    window.addEventListener('auth-logout', handleAuthLogout);

    return () => {
      window.removeEventListener('auth-logout', handleAuthLogout);
    };
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const ref = params.get('ref');
    const moduleId = params.get('module_id');
    const cookieOptions = { path: '/', sameSite: 'Lax' };

    if (ref) Cookies.set('user_refresh_token', ref, cookieOptions);
    if (moduleId) Cookies.set('module_id', String(moduleId), cookieOptions);

    const refreshToken = Cookies.get('user_refresh_token');
    const accessToken = Cookies.get('user_access_token');

    // ✅ Handle token refresh
    if (refreshToken && !accessToken) {
      fetch(`${import.meta.env.VITE_AUTH_API_BASE_URL}/user_mgmt/organizations/refresh-token`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${refreshToken}` },
      })
        .then((res) => {
          if (!res.ok) throw new Error('Refresh failed');
          return res.json();
        })
        .then((data) => {
          const token = data?.access_token || data?.data?.access_token;
          if (token) {
            Cookies.set('user_access_token', token, cookieOptions);
            return primeToken();
          }
          return undefined;
        })
        .catch((err) => {
          console.error('Access token fetch failed', err);

          Cookies.remove('user_access_token');
          Cookies.remove('user_refresh_token');
          setUserIdentity(null);
        })
        .finally(() => {
          setAuthLoading(false); // ✅ IMPORTANT
        });
    } else {
      if (accessToken) {
        primeToken().finally(() => setAuthLoading(false));
      } else {
        setAuthLoading(false); // ✅ IMPORTANT
      }
    }

    // Clean URL
    if (ref || moduleId) {
      params.delete('ref');
      params.delete('module_id');
      const clean = `${window.location.pathname}${params.toString() ? `?${params}` : ''}`;
      window.history.replaceState({}, '', clean);
    }
  }, []);

  // ✅ FIXED AUTH CHECK
  const isAuthenticated = !!Cookies.get('user_access_token');

  // ✅ Prevent UI render until auth is ready
  if (authLoading) {
    return null; // or loader
  }

  const callingFeature = String(userIdentity?.callingFeature || '').trim().toLowerCase();
  const isSipIntegration = callingFeature === 'sip-integration';

  return (
    <ErrorBoundary>
      <Router>
        <div className={`min-h-screen ${mode === 'dark' ? 'bg-slate-900 text-slate-100' : 'bg-slate-50 text-slate-800'}`}>

          {isAuthenticated && !isSipIntegration && (
            <>
              <Header
                sidebarOpen={sidebarOpen}
                onToggleSidebar={() => setSidebarOpen((prev) => !prev)}
              />
              <Sidebar
                open={sidebarOpen}
                onClose={() => setSidebarOpen(false)}
              />
            </>
          )}

          <main
            className={`transition-all duration-200 ${isAuthenticated && !isSipIntegration ? 'pt-14' : ''} ${
              isAuthenticated && !isSipIntegration && (sidebarOpen ? 'md:pl-60' : 'md:pl-[4.5rem]')
            }`}
          >
            {isSipIntegration ? (
              <SipIntegrationApp />
            ) : (
              <div className="mx-auto max-w-7xl px-4 py-5 sm:px-5">
                <Routes>
                  <Route path="/sip/*" element={<Navigate to="/dashboard" replace />} />
                  <Route path="/" element={<Dashboard />} />
                  <Route path="/login" element={<Dashboard />} />

                  <Route element={<ProtectedRoute />}>
                    <Route path="/dashboard" element={<Dashboard />} />
                    <Route path="/single-call" element={<Calls />} />
                    <Route path="/bulk-calls" element={<Calls />} />
                    <Route path="/vendor-call" element={<VendorCall />} />
                    <Route path="/incoming-calls" element={<IncomingCalls />} />
                    <Route path="/campaigns" element={<Campaigns />} />
                    <Route path="/mobile-numbers" element={<MobileNumbers />} />
                    <Route path="/crm-fields" element={<CRMFields />} />
                    <Route path="/call-history" element={<CallHistory />} />
                    <Route path="/ws-health" element={<WsHealth />} />
                    <Route path="/sms-reports" element={<SmsReports />} />
                    <Route path="/chatbot-reports" element={<ChatbotReports />} />
                    <Route path="/sip-status/:callSid" element={<SIPStatus />} />
                    <Route path="/routes" element={<RoutesPage />} />
                    <Route path="/vendor-configuration" element={<VendorConfiguration />} />
                    <Route path="/vendor_configuration" element={<VendorConfiguration />} />
                    <Route path="/ai-provider-config" element={<TenantProviderSettings />} />
                    <Route path="/notifications" element={<NotificationsPage />} />
                    <Route path="/bot-management" element={<BotManagement />} />
                    <Route path="/knowledge-chatbot" element={<KnowledgeChatbot />} />
                    <Route path="/agent-panel" element={<AgentPanel />} />
                    <Route path="/agent-panel/:botId/test-call" element={<AgentTestCall />} />
                  </Route>
                </Routes>
              </div>
            )}
          </main>

          {isAuthenticated && !isSipIntegration && <ChatbotFloatingWidget />}
        </div>
      </Router>
    </ErrorBoundary>
  );
}

export default App;
