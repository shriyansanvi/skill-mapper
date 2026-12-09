import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { jwtDecode } from 'jwt-decode';
import { api, API_URL, ACCESS_KEY, REFRESH_KEY, clearSession, refreshAccessToken } from '../api.js';
import { AuthContext } from './useAuth.js';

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
    } finally {
      setLoading(false);
    }
  }, []);

  const register = useCallback(async (username, password) => {
    setLoading(true);
    try {
      await api.post('/api/register/', { username, password });
      return true;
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
