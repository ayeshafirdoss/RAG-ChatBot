import { useMemo } from 'react';
// import { authApi } from './authApi'; // ✅ use your existing authApi with interceptor
import { authApi } from './useAuthAxiosInstance';
/**
 * ✅ Default axios instance hook
 * - Uses centralized authApi
 * - Includes:
 *   ✔ Authorization header (access token)
 *   ✔ Refresh token handling
 *   ✔ Retry on 401
 */
export const useDefaultAxiosInstance = () => {
  return useMemo(() => authApi, []);
};