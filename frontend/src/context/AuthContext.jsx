import React, { createContext, useState, useContext, useEffect, useCallback } from 'react';
import axios from 'axios';
import { jwtDecode } from 'jwt-decode';

export const API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

// Axios instance with base URL — import this in every page instead of raw axios
export const api = axios.create({ baseURL: API_URL });

const ACCESS_KEY = 'access_token';
const REFRESH_KEY = 'refresh_token';

// Components subscribe to these so React state follows token changes made
// outside the provider (silent refresh, failed refresh).
const emit = (name) => window.dispatchEvent(new Event(name));

const clearSession = () => {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
};

// Read the token at request time. Registered once at module level so it is in
// place before any child component's first fetch (child effects run before the
// provider's own effects, so an interceptor added in useEffect would be late).
api.interceptors.request.use((config) => {
  const token = localStorage.getItem(ACCESS_KEY);
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// Exchange the refresh token for a new access token. Single-flight: if several
// requests 401 at once they all wait on the same refresh call.
let refreshPromise = null;
const refreshAccessToken = () => {
  const refresh = localStorage.getItem(REFRESH_KEY);
  if (!refresh) return Promise.resolve(null);
  if (!refreshPromise) {
    // Plain axios, not `api`, so this call can't recurse into the interceptor below.
    refreshPromise = axios.post(`${API_URL}/api/token/refresh/`, { refresh })
      .then(({ data }) => {
        localStorage.setItem(ACCESS_KEY, data.access);
        if (data.refresh) localStorage.setItem(REFRESH_KEY, data.refresh); // rotated token
        emit('auth:token');
        return data.access;
      })
      .catch(() => {
        // Refresh tokens are single-use. If another tab already rotated it, our copy is
        // blacklisted but the session is fine — adopt that tab's tokens instead of logging out.
        const current = localStorage.getItem(REFRESH_KEY);
        if (current && current !== refresh) {
          emit('auth:token');
          return localStorage.getItem(ACCESS_KEY);
        }
        clearSession();
        emit('auth:logout');
        return null;
      })
      .finally(() => { refreshPromise = null; });
  }
  return refreshPromise;
};

// On a 401, refresh once and replay the request. Skip the login/refresh
// endpoints themselves (a wrong password is also a 401).
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const original = error.config;
    const status = error.response?.status;
    if (status !== 401 || !original || original._retried || original.url?.includes('/api/token/')) {
      return Promise.reject(error);
    }
    original._retried = true;
    const newToken = await refreshAccessToken();
    if (!newToken) return Promise.reject(error);
    original.headers.Authorization = `Bearer ${newToken}`;
    return api(original);
  }
);

// DRF puts permission/throttle messages in `detail` and our views use `error`.
export const apiErrorMessage = (err, fallback) =>
  err?.response?.data?.detail || err?.response?.data?.error || fallback;

const AuthContext = createContext();

export const useAuth = () => useContext(AuthContext);

export const AuthProvider = ({ children }) => {
  // Persist token across page refreshes
  const [token, setToken] = useState(() => localStorage.getItem(ACCESS_KEY));
  const [isEmployer, setIsEmployer] = useState(() => {
    const t = localStorage.getItem(ACCESS_KEY);
    if (!t) return false;
    try { return jwtDecode(t).is_employer ?? false; } catch { return false; }
  });
  const [loading, setLoading] = useState(false);

  // Follow token changes made by the silent refresh / failed refresh
  useEffect(() => {
    const onToken = () => {
      const t = localStorage.getItem(ACCESS_KEY);
      setToken(t);
      try { setIsEmployer(jwtDecode(t).is_employer ?? false); } catch { /* keep current */ }
    };
    const onLogout = () => { setToken(null); setIsEmployer(false); };
    window.addEventListener('auth:token', onToken);
    window.addEventListener('auth:logout', onLogout);
    return () => {
      window.removeEventListener('auth:token', onToken);
      window.removeEventListener('auth:logout', onLogout);
    };
  }, []);

  // Refresh shortly before the access token expires so users aren't interrupted.
  // If the refresh token is also gone/expired, refreshAccessToken logs the user out.
  useEffect(() => {
    if (!token) return;
    let exp;
    try { ({ exp } = jwtDecode(token)); } catch { clearSession(); setToken(null); return; }
    // Refresh 60s early, or at the halfway point for very short-lived tokens
    const remaining = Math.max(exp * 1000 - Date.now(), 0);
    const msUntilRefresh = remaining - Math.min(60_000, remaining / 2);
    const timer = setTimeout(refreshAccessToken, msUntilRefresh);
    return () => clearTimeout(timer);
  }, [token]);

  const login = useCallback(async (username, password) => {
    setLoading(true);
    try {
      const { data } = await api.post('/api/token/', { username, password });
      const receivedToken = data.access;
      localStorage.setItem(ACCESS_KEY, receivedToken);
      if (data.refresh) localStorage.setItem(REFRESH_KEY, data.refresh);
      setToken(receivedToken);
      const decoded = jwtDecode(receivedToken);
      setIsEmployer(decoded.is_employer ?? false);
      return true;
    } catch (error) {
      throw error;
    } finally {
      setLoading(false);
    }
  }, []);

  const register = useCallback(async (username, password) => {
    setLoading(true);
    try {
      await api.post('/api/register/', { username, password });
      return true;
    } catch (error) {
      throw error;
    } finally {
      setLoading(false);
    }
  }, []);

  const logout = useCallback(() => {
    // Revoke the refresh token server-side. Fire-and-forget with plain axios: we're
    // logging out regardless of the outcome, and no Authorization header should be sent.
    const refresh = localStorage.getItem(REFRESH_KEY);
    if (refresh) axios.post(`${API_URL}/api/logout/`, { refresh }).catch(() => {});
    clearSession();
    setToken(null);
    setIsEmployer(false);
  }, []);

  const value = { token, isEmployer, loading, login, register, logout };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};
