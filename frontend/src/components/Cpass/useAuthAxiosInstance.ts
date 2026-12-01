import axios from 'axios';
import Cookies from 'js-cookie';

const fastBaseUrl = import.meta.env.VITE_AUTH_API_BASE_URL;

export const authApi = axios.create({
  baseURL: fastBaseUrl,
  headers: {
    'Content-Type': 'application/json',
  },
});

let isRefreshing = false;
let refreshSubscribers: ((token: string) => void)[] = [];

const subscribeTokenRefresh = (callback: (token: string) => void) => {
  refreshSubscribers.push(callback);
};

const onTokenRefreshed = (newToken: string) => {
  refreshSubscribers.forEach((callback) => callback(newToken));
  refreshSubscribers = [];
};

// ✅ Dedicated logout helper
const logoutUser = () => {
  try {
    Cookies.remove('user_access_token');
    Cookies.remove('user_refresh_token');
    sessionStorage.clear();
    localStorage.clear();
  } catch (err) {
    console.error('Error clearing session:', err);
  }

  setTimeout(() => {
    window.location.replace(`${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`);
  }, 100);
};

// ✅ Plain axios instance for refresh (no interceptors)
const refreshToken = async (): Promise<string> => {
  if (isRefreshing) {
    return new Promise<string>((resolve) => subscribeTokenRefresh(resolve));
  }

  isRefreshing = true;
  try {
    const refreshToken = Cookies.get('user_refresh_token');
    if (!refreshToken) throw new Error('No refresh token available.');

    const { data } = await axios.post(
      `${fastBaseUrl}/user_mgmt/organizations/refresh-token`,
      null,
      { headers: { Authorization: `Bearer ${refreshToken}` } }
    );

    const newAccessToken = data.access_token;
    Cookies.set('user_access_token', newAccessToken);

    onTokenRefreshed(newAccessToken);
    isRefreshing = false;

    console.log('✅ Token refreshed successfully.');
    return newAccessToken;
  } catch (error: any) {
    console.error('❌ Refresh token failed:', error?.response?.status, error);

    isRefreshing = false;

    // Force logout if refresh token invalid or expired
    if (error?.response?.status === 401 || error?.response?.status === 403) {
      logoutUser();
    }

    throw error;
  }
};

// --- Request interceptor ---
authApi.interceptors.request.use((config) => {
  const token = Cookies.get('user_access_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// --- Response interceptor ---
authApi.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;

    if (error.response?.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true;

      try {
        const newToken = await refreshToken();
        originalRequest.headers.Authorization = `Bearer ${newToken}`;
        return authApi(originalRequest);
      } catch (refreshError) {
        // Logout handled in refreshToken()
        return Promise.reject(refreshError);
      }
    }

    return Promise.reject(error);
  }
);
