import axios from 'axios';
import Cookies from 'js-cookie';
import { API_BASE_URL } from '../utils/constants';

// Create axios instance
const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

/**
 * ✅ UPDATED: Get access token from cookies instead of localStorage
 * - Replace 'access_token' with actual cookie name if different
 * - decodeURIComponent handles encoded cookie values safely
 */
const getStoredAccessToken = () => {
  if (typeof window !== 'undefined') {
    const cookieToken = Cookies.get('user_access_token');
    if (cookieToken) return cookieToken;
    const stored = localStorage.getItem('accessToken');
    if (stored) return stored;
  }
  return '';
};

// Request interceptor to attach bearer token
api.interceptors.request.use(
  (config) => {
    const accessToken = getStoredAccessToken();

    /**
     * ✅ Automatically attach access token in Authorization header
     * Header format: Authorization: Bearer <token>
     */
    if (accessToken) {
      config.headers['Authorization'] = `Bearer ${accessToken}`;
      config.headers['user_access_token'] = accessToken;
    }

    const refreshToken = Cookies.get('user_refresh_token');
    if (refreshToken) {
      config.headers['user_refresh_token'] = refreshToken;
    }

    const moduleId = Cookies.get('module_id');
    if (moduleId) {
      config.headers['module_id'] = moduleId;
    }

    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

// Response interceptor for error handling
api.interceptors.response.use(
  (response) => {
    const newToken = response?.headers?.['x-new-access-token'];
    if (newToken) {
      Cookies.set('user_access_token', newToken, { path: '/', sameSite: 'Lax' });
      localStorage.setItem('accessToken', newToken);
    }
    return response;
  },
  (error) => {
    if (error.response) {
      // Server responded with error status
      const { status, data } = error.response;

      const errorMessage =
        data?.error_message ||
        data?.error ||
        data?.detail ||
        data?.message ||
        error.message;

      if (status === 401) {
        /**
         * Token expired / unauthorized — stay on the current page.
         * Visiting by IP has no CPASS cookies, so a 401 must not send
         * the browser to the org login home.
         */
        console.error('Authentication failed. Please check your API key or token.');
      } else if (status === 404) {
        console.error('Resource not found');
      } else if (status >= 500) {
        console.error('Server error:', errorMessage);
      }

      return Promise.reject({
        status,
        message: errorMessage,
        data: data,
      });
    } else if (error.request) {
      // Request made but no response received
      console.error('Network error. Please check your connection.');
      return Promise.reject({
        status: 0,
        message: 'Network error. Please check your connection.',
      });
    } else {
      // Something else happened
      return Promise.reject(error);
    }
  }
);

export default api;
