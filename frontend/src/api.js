import axios from 'axios';

export const API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

// Axios instance with base URL — import this in every page instead of raw axios.
// Also holds the token storage + silent-refresh logic (kept out of the React
// component file so hot reload keeps working).
export const api = axios.create({ baseURL: API_URL });

export const ACCESS_KEY = 'access_token';
export const REFRESH_KEY = 'refresh_token';

// Components subscribe to these so React state follows token changes made
// outside the provider (silent refresh, failed refresh).
const emit = (name) => window.dispatchEvent(new Event(name));

export const clearSession = () => {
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
export const refreshAccessToken = () => {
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
