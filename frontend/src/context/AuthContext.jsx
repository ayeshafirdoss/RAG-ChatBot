import { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { logout as logoutService } from '../services/authService';

const AuthContext = createContext(null);

const getStoredValue = (key, fallback = '') => {
  if (typeof window === 'undefined') {
    return fallback;
  }
  return localStorage.getItem(key) || fallback;
};

export const AuthProvider = ({ children }) => {
  const [accessToken, setAccessToken] = useState(() => {
    return getStoredValue('accessToken', '');
  });
  const [tokenExpiry, setTokenExpiry] = useState(() => {
    return getStoredValue('tokenExpiry', '');
  });
  const [accountId, setAccountId] = useState(() => {
    return getStoredValue('accountId', '');
  });
  const [clientInfo, setClientInfo] = useState(() => {
    if (typeof window === 'undefined') return null;
    const stored = localStorage.getItem('clientInfo');
    if (stored) {
      try {
        return JSON.parse(stored);
      } catch {
        localStorage.removeItem('clientInfo');
      }
    }
    return null;
  });
  const [userIdentity, setUserIdentity] = useState(() => {
    if (typeof window === 'undefined') return null;
    const stored = localStorage.getItem('userIdentity');
    if (stored) {
      try {
        return JSON.parse(stored);
      } catch {
        localStorage.removeItem('userIdentity');
      }
    }
    return null;
  });

  useEffect(() => {
    if (accessToken) {
      localStorage.setItem('accessToken', accessToken);
    } else {
      localStorage.removeItem('accessToken');
    }
  }, [accessToken]);

  useEffect(() => {
    if (accountId) {
      localStorage.setItem('accountId', accountId);
    } else {
      localStorage.removeItem('accountId');
    }
  }, [accountId]);

  useEffect(() => {
    if (clientInfo) {
      localStorage.setItem('clientInfo', JSON.stringify(clientInfo));
    } else {
      localStorage.removeItem('clientInfo');
    }
  }, [clientInfo]);

  useEffect(() => {
    if (userIdentity) {
      localStorage.setItem('userIdentity', JSON.stringify(userIdentity));
    } else {
      localStorage.removeItem('userIdentity');
    }
  }, [userIdentity]);

  useEffect(() => {
    if (tokenExpiry) {
      localStorage.setItem('tokenExpiry', tokenExpiry);
    } else {
      localStorage.removeItem('tokenExpiry');
    }
  }, [tokenExpiry]);

  const clearSession = useCallback(() => {
    setAccessToken('');
    setTokenExpiry('');
    setAccountId('');
    setClientInfo(null);
    setUserIdentity(null);
  }, []);

  const logout = useCallback(async () => {
    if (accessToken) {
      try {
        await logoutService();
      } catch (err) {
        console.error('Logout failed', err);
      }
    }
    clearSession();
  }, [accessToken, clearSession]);

  const expiryTimerRef = useRef(null);

  useEffect(() => {
    if (expiryTimerRef.current) {
      clearTimeout(expiryTimerRef.current);
      expiryTimerRef.current = null;
    }

    if (!accessToken || !tokenExpiry) {
      return;
    }

    const expiryMs = Date.parse(tokenExpiry);
    if (Number.isNaN(expiryMs)) {
      return;
    }

    const delay = expiryMs - Date.now();
    if (delay <= 0) {
      clearSession();
      return;
    }

    expiryTimerRef.current = window.setTimeout(() => {
      clearSession();
    }, delay);

    return () => {
      if (expiryTimerRef.current) {
        clearTimeout(expiryTimerRef.current);
        expiryTimerRef.current = null;
      }
    };
  }, [accessToken, tokenExpiry, logout, clearSession]);

  useEffect(() => {
    const handler = () => clearSession();
    if (typeof window !== 'undefined') {
      window.addEventListener('auth-logout', handler);
      return () => {
        window.removeEventListener('auth-logout', handler);
      };
    }
    return undefined;
  }, [clearSession]);

  const value = {
    accessToken,
    setAccessToken,
    tokenExpiry,
    setTokenExpiry,
    accountId,
    setAccountId,
    clientInfo,
    setClientInfo,
    userIdentity,
    setUserIdentity,
    isAuthenticated: !!accessToken,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return context;
};
