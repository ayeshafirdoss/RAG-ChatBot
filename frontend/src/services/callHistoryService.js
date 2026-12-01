import api from './api';
import Cookies from 'js-cookie';

/**
 * ✅ Fetch call history (no change)
 * - Uses axios instance
 * - Authorization header automatically added via interceptor
 */
export const getCallHistory = async (params = {}) => {
  const response = await api.get('/api/v1/call-history', { params });
  return response.data;
};

export const downloadCallHistory = async (params = {}) => {
  const filtered = Object.fromEntries(
    Object.entries(params).filter(
      ([, value]) => value !== '' && value !== null && value !== undefined && value !== false
    )
  );
  const response = await api.get('/api/v1/call-history/export', {
    params: filtered,
    responseType: 'blob',
  });
  return response.data;
};

/**
 * 🔐 Helper: Get access token from cookies
 * - Replace 'access_token' if cookie name is different
 */
const getStoredAccessToken = () => {
  if (typeof window !== 'undefined') {
    const cookieToken = Cookies.get('user_access_token');
    if (cookieToken) return cookieToken;
    return localStorage.getItem('accessToken') || '';
  }
  return '';
};

/**
 * ⚠️ IMPORTANT:
 * This function returns a URL (not axios call)
 * → Interceptor will NOT work here
 * → So we manually attach token in query params
 */
export const getCallHistoryStreamUrl = (params = {}) => {
  // Remove empty params
  const filtered = Object.fromEntries(
    Object.entries(params).filter(
      ([, value]) => value !== '' && value !== null && value !== undefined
    )
  );

  // ✅ Get token from cookie
  const token = getStoredAccessToken();

  /**
   * ✅ Attach token to query params
   * Reason:
   * - Browser (audio/video/window.open) cannot send Authorization headers
   */
  if (token) {
    filtered.access_token = token; // confirm key name with backend if needed
  }

  const qs = new URLSearchParams(filtered).toString();
  const base = `${api.defaults.baseURL}/api/v1/call-history/stream`;

  return `${base}${qs ? `?${qs}` : ''}`;
};

/**
 * ✅ Fetch recording as blob (no change)
 * - Uses axios → interceptor adds token automatically
 */
export const getCallRecordingBlob = async (callSid) => {
  const response = await api.get(
    `/api/v1/call-history/${callSid}/recording`,
    {
      responseType: 'blob',
    }
  );
  return response.data;
};