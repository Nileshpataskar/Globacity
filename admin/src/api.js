/* REST client for the Django API: JWT auth with refresh, error messages, paged list helper. */

export const API_BASE =
  import.meta.env.VITE_API_URL || `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

const store = {
  get(k) {
    try { return localStorage.getItem(k); } catch { return null; }
  },
  set(k, v) {
    try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* storage unavailable */ }
  },
};

export const tokens = {
  access: store.get('ga_access'),
  refresh: store.get('ga_refresh'),
  save(access, refresh) {
    this.access = access;
    store.set('ga_access', access);
    if (refresh) {
      this.refresh = refresh;
      store.set('ga_refresh', refresh);
    }
  },
  clear() {
    this.access = this.refresh = null;
    store.set('ga_access', null);
    store.set('ga_refresh', null);
  },
};

export class ApiError extends Error {
  constructor(message, status, data = null) {
    super(message);
    this.status = status;
    this.data = data;
    /** Machine-readable reason, e.g. 'two_factor_setup_required' (403) or the first field with an error (400). */
    this.code = data && typeof data === 'object' && !Array.isArray(data)
      ? (typeof data.code === 'string' ? data.code : Object.keys(data)[0] || null)
      : null;
  }
}

/** Shown in "Signed-in devices", e.g. "Admin dashboard · Chrome on macOS". */
export const DEVICE_NAME = (() => {
  const ua = navigator.userAgent || '';
  const browser = /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox'
    : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : 'Browser';
  const os = /iPhone|iPad/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Mac OS X/.test(ua) ? 'macOS'
    : /Windows/.test(ua) ? 'Windows' : /Linux/.test(ua) ? 'Linux' : '';
  return `Admin dashboard - ${browser}${os ? ` on ${os}` : ''}`;
})();

function pickMessage(data) {
  if (data == null) return null;
  if (typeof data === 'string') return data;
  if (Array.isArray(data)) return data.length ? pickMessage(data[0]) : null;
  if (typeof data === 'object') {
    if (data.detail) return pickMessage(data.detail);
    for (const [k, v] of Object.entries(data)) {
      const m = pickMessage(v);
      if (m) return k === 'non_field_errors' ? m : `${k.replace(/_/g, ' ')}: ${m}`;
    }
  }
  return null;
}

let refreshing = null;
let onExpired = () => {};
export const setOnSessionExpired = (fn) => { onExpired = fn; };
/** Called when a management API refuses with a 2FA policy code ('two_factor_setup_required' / 'two_factor_required'). */
let onTwoFactor = () => {};
export const setOnTwoFactor = (fn) => { onTwoFactor = fn; };
const TWO_FACTOR_CODES = ['two_factor_setup_required', 'two_factor_required'];

async function refreshToken() {
  const res = await fetch(`${API_BASE}/auth/token/refresh/`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refresh: tokens.refresh }),
  });
  if (!res.ok) {
    const err = new ApiError('Session expired. Please log in again.', res.status);
    if (res.status === 400 || res.status === 401) {
      tokens.clear();
      onExpired();
    }
    throw err;
  }
  const data = await res.json();
  tokens.save(data.access, data.refresh);
}

async function send(method, path, body, { auth = true, query, device = false, raw = false } = {}) {
  const url = new URL(API_BASE + path);
  for (const [k, v] of Object.entries(query || {})) {
    if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v);
  }
  const call = (withDevice) => fetch(url, {
    method,
    headers: {
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      ...(auth && tokens.access ? { Authorization: `Bearer ${tokens.access}` } : {}),
      ...(withDevice ? { 'X-Device-Name': DEVICE_NAME } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  // Sign-in calls name the device. If the server's CORS setup doesn't allow that header yet, the browser
  // blocks the request before it is sent; try once more without it so signing in still works.
  const once = async () => {
    if (!device) return call(false);
    try { return await call(true); } catch { return call(false); }
  };
  let res;
  try {
    res = await once();
    if (res.status === 401 && auth && tokens.refresh) {
      await (refreshing ??= refreshToken().finally(() => { refreshing = null; }));
      res = await once();
    }
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(`Cannot reach the server at ${API_BASE}. Is the backend running?`, 0);
  }
  if (res.ok && raw) return res;
  if (res.status === 204) return null;
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = /^\s*</.test(text) ? null : text; } // HTML error pages: no raw markup
  if (!res.ok) {
    if (data == null && res.status >= 500) {
      throw new ApiError('Something went wrong on the server. Refresh the page to check whether your change was saved, then try again; '
        + 'if it keeps happening, report it.', res.status);
    }
    const err = new ApiError(pickMessage(data) || `Request failed (${res.status})`, res.status, data);
    if (res.status === 401 && auth && tokens.access) {
      // Still refused after a refresh: this device was signed out (remotely, or after a role change).
      tokens.clear();
      onExpired();
    } else if (res.status === 403 && TWO_FACTOR_CODES.includes(err.code)) {
      onTwoFactor(err.code, err.message);
    }
    throw err;
  }
  return data;
}

export const request = (method, path, body, opts) => send(method, path, body, opts);

export const api = {
  get: (path, query) => request('GET', path, undefined, { query }),
  post: (path, body = {}, opts) => request('POST', path, body, opts),
  patch: (path, body) => request('PATCH', path, body),
  del: (path) => request('DELETE', path),
  /** A file response (e.g. CSV export): `{ blob, filename, headers }`. */
  async download(path, query) {
    const res = await send('GET', path, undefined, { query, raw: true });
    const name = /filename="?([^";]+)"?/.exec(res.headers.get('Content-Disposition') || '')?.[1];
    return { blob: await res.blob(), filename: name || 'download', headers: res.headers };
  },
  /** Every page of a list endpoint (the API returns at most 100 per page). */
  async listAll(path, query = {}) {
    const out = [];
    for (let page = 1; page < 50; page++) {
      const data = await request('GET', path, undefined, { query: { page_size: 100, page, ...query } });
      if (Array.isArray(data)) return data;
      out.push(...data.results);
      if (!data.next) break;
    }
    return out;
  },
};
