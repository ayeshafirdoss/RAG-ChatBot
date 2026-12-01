import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import toast from 'react-hot-toast';
import { login } from '../services/authService';
import { useAuth } from '../context/AuthContext';
import ReactLogo from '../assets/login_img.png';

const Login = () => {
  const { setAccessToken, setAccountId, setClientInfo, setTokenExpiry, isAuthenticated } = useAuth();
  const [clientId, setClientId] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    if (isAuthenticated) {
      navigate('/dashboard', { replace: true });
    }
  }, [isAuthenticated, navigate]);

  const handleSubmit = async (event) => {
    event.preventDefault();
    setLoading(true);
    try {
      const data = await login(clientId.trim(), password);
      if (typeof window !== 'undefined') {
        if (data.access_token) {
          localStorage.setItem('accessToken', data.access_token);
        }
        if (data.token_expires_at) {
          localStorage.setItem('tokenExpiry', data.token_expires_at);
        }
      }
      setAccessToken(data.access_token);
      setTokenExpiry(data.token_expires_at || '');
      setAccountId(data.client_id);
      setClientInfo({
        clientName: data.client_name,
        contactEmail: data.contact_email,
        contactPhone: data.contact_phone,
        rateLimitPerSecond: data.rate_limit_per_second,
      });
      toast.success(`Welcome, ${data.client_name || data.client_id}!`);
    } catch (error) {
      const message =
        error?.response?.data?.detail ||
        error?.response?.data?.message ||
        error?.message ||
        'Login failed';
      toast.error(message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-100 px-4 py-16">
      <div className="w-full max-w-7xl rounded-[40px] bg-transparent shadow-2xl">
        <div className="grid lg:grid-cols-2 gap-0 rounded-[40px] overflow-hidden bg-white">
          {/* <div className="flex items-center justify-center bg-transparent">
            <img
              src={ReactLogo}
              alt="AI dashboard"
              className="h-full w-full object-cover object-center "
            />
          </div> */}
          <div className="flex items-center justify-center bg-transparent h-full">
            <div className="relative w-full h-full">
              <img
                src={ReactLogo}
                alt="AI dashboard"
                className="w-full h-full object-cover object-center"
              />
              <div className="absolute inset-0 bg-black/40 pointer-events-none"></div>
            </div>
          </div>

          <div className="p-8 lg:p-14 flex flex-col justify-center min-h-[32rem]">
            <h2 className="text-3xl font-semibold text-slate-900">Sign in ConVox ATP</h2>
            <p className="text-sm text-slate-500 mt-1">Please login to continue to your dashboard.</p>
            <form className="mt-8 flex flex-col gap-5" onSubmit={handleSubmit}>
              <div className="space-y-2">
                <label className="text-sm font-medium text-slate-500" htmlFor="client-id">
                  Your Username
                </label>
                <div className="flex items-center gap-3 rounded-full border border-slate-200 bg-white px-5 py-3 text-sm text-slate-700 shadow-sm">
                  <span className="text-lg text-slate-400">👤</span>
                  <input
                    id="client-id"
                    name="clientId"
                    type="text"
                    required
                    value={clientId}
                    onChange={(event) => setClientId(event.target.value)}
                    placeholder="Username"
                    className="flex-1 border-0 bg-transparent text-sm focus:outline-none"
                  />
                </div>
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium text-slate-500" htmlFor="password">
                  Your Password
                </label>
                <div className="flex items-center gap-3 rounded-full border border-slate-200 bg-white px-5 py-3 text-sm text-slate-700 shadow-sm">
                  <span className="text-lg text-slate-400">🔒</span>
                  <input
                    id="password"
                    name="password"
                    type="password"
                    required
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    placeholder="Password"
                    className="flex-1 border-0 bg-transparent text-sm focus:outline-none"
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={loading}
                className="rounded-full bg-slate-900 px-10 py-3 text-sm font-semibold uppercase tracking-widest text-white shadow-2xl transition hover:bg-slate-800 disabled:opacity-60"
              >
                {loading ? 'Signing in…' : 'Sign in'}
              </button>
            </form>
            <p className="mt-10 text-sm text-slate-500">
              Powered by{' '}
              <a
                href="https://www.deepijatel.com"
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-blue-600 hover:text-blue-500"
              >
                @Deepija Telecom Pvt. Ltd
              </a>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Login;
