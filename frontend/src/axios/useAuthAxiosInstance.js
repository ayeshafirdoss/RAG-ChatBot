import axios from 'axios';
import Cookies from 'js-cookie';

const baseUrl = import.meta.env.VITE_AUTH_API_BASE_URL;
const cookieOptions = { path: '/', sameSite: 'Lax' };

export const authApi = axios.create({
  baseURL: baseUrl,
  headers: {
    'Content-Type': 'application/json',
  },
});

let isRefreshing = false;
let refreshSubscribers = [];

const subscribeTokenRefresh = (callback) => {
  refreshSubscribers.push(callback);
};

const onTokenRefreshed = (newToken) => {
  refreshSubscribers.forEach((callback) => callback(newToken));
  refreshSubscribers = [];
};

const logoutUser = () => {
  try {
    Cookies.remove('user_access_token', cookieOptions);
    Cookies.remove('user_refresh_token', cookieOptions);
    sessionStorage.clear();
    localStorage.clear();
  } catch (err) {
    console.error('Error clearing session:', err);
  }

  setTimeout(() => {
    window.location.replace(`${import.meta.env.VITE_AUTH_UI_BASE_URL}/org/login`);
  }, 100);
};

const refreshToken = async () => {
  if (isRefreshing) {
    return new Promise((resolve) => subscribeTokenRefresh(resolve));
  }

  isRefreshing = true;
  try {
    const refreshTokenValue = Cookies.get('user_refresh_token');
    if (!refreshTokenValue) throw new Error('No refresh token available.');

    const { data } = await axios.post(
      `${baseUrl}/user_mgmt/organizations/refresh-token`,
      null,
      { headers: { Authorization: `Bearer ${refreshTokenValue}` } }
    );

    const newAccessToken = data.access_token;
    Cookies.set('user_access_token', newAccessToken, cookieOptions);

    onTokenRefreshed(newAccessToken);
    isRefreshing = false;

    return newAccessToken;
  } catch (error) {
    console.error('Refresh token failed:', error?.response?.status, error);

    isRefreshing = false;

    if (error?.response?.status === 401 || error?.response?.status === 403) {
      logoutUser();
    }

    throw error;
  }
};

authApi.interceptors.request.use((config) => {
  const token = Cookies.get('user_access_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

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
        return Promise.reject(refreshError);
      }
    }

    return Promise.reject(error);
  }
);
