import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, setOnSessionExpired, setOnTwoFactor, tokens } from './api.js';
import { F } from './resources.js';

const SessionContext = createContext(null);
export const useSession = () => useContext(SessionContext);

const MANAGER_ROLES = ['admin', 'manager'];
/** Can read every management page but never change anything. */
export const READ_ONLY_ROLES = ['auditor', 'committee'];
/** Billing only: may change charge types and bills, and read everything else. */
export const FINANCE_ROLES = ['finance'];
/** Roles that may sign in to this dashboard (guards and facility staff use the mobile app). */
const DASHBOARD_ROLES = [...MANAGER_ROLES, ...FINANCE_ROLES, ...READ_ONLY_ROLES];
/** Who may read the audit log. */
const AUDIT_ROLES = ['admin', 'auditor'];

export const ROLE_LABELS = {
  admin: 'Community admin', manager: 'Facility / community manager', guard: 'Security guard',
  committee: 'Board / committee member', finance: 'Finance admin', auditor: 'Auditor',
  facility: 'Technician / facility staff', other: 'Other',
};

/** Highest role first: shown in the top bar. */
const SHORT_ROLE_LABELS = { admin: 'Community admin', manager: 'Manager', finance: 'Finance admin', auditor: 'Auditor', committee: 'Committee member' };

const EMPTY = { loading: false, user: null, roles: null, communities: [], error: null, twoFactor: null };

/** Who is signed in, what they manage, and which community is selected. */
export function SessionProvider({ children }) {
  const [state, setState] = useState({ loading: true, user: null, roles: null, communities: [], error: null });
  const [communityId, setCommunityId] = useState(() => {
    try { return localStorage.getItem('ga_community'); } catch { return null; }
  });
  const [summaryVersion, setSummaryVersion] = useState(0);
  const [toast, setToast] = useState(null);

  const notify = useCallback((message, error = false) => {
    setToast({ message, error, id: Date.now() });
  }, []);

  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(null), 3500);
    return () => clearTimeout(t);
  }, [toast]);

  /** `quiet` refreshes without the full-page loader (e.g. after turning on 2FA). */
  const load = useCallback(async ({ quiet = false } = {}) => {
    if (!tokens.access) {
      setState(EMPTY);
      return;
    }
    if (!quiet) setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const [user, roles] = await Promise.all([api.get('/me/'), api.get('/me/roles/')]);
      const canUse = roles.is_platform_admin || roles.roles.some((r) => DASHBOARD_ROLES.includes(r.role));
      if (!canUse) {
        tokens.clear();
        setState({ ...EMPTY,
          error: 'This account has no dashboard role. Residents, guards and facility staff use the mobile app.' });
        return;
      }
      // Policy: this admin must turn on 2FA first; management APIs refuse until then, so only Security works.
      let twoFactor = user.two_factor_setup_required
        ? { code: 'two_factor_setup_required', detail: 'Turn on two-factor authentication to use the dashboard.' }
        : null;
      let communities = [];
      if (!twoFactor) {
        try {
          communities = await api.listAll('/manage/communities/');
        } catch (e) {
          if (e.code !== 'two_factor_setup_required') throw e;
          twoFactor = { code: e.code, detail: e.message };
        }
      }
      setState({ loading: false, user, roles, communities, error: null, twoFactor });
    } catch (e) {
      if (!tokens.access) {
        setState((s) => ({ ...EMPTY, error: s.error }));
      } else {
        setState((s) => ({ ...s, loading: false, error: e.message }));
      }
    }
  }, []);

  useEffect(() => {
    setOnSessionExpired(() => setState({ ...EMPTY, error: 'Your session ended (expired or signed out from another device). Please sign in again.' }));
    setOnTwoFactor((code, detail) => {
      if (code === 'two_factor_required') {
        // This token was issued without the authenticator code: sign in again to get a 2FA session.
        tokens.clear();
        setState({ ...EMPTY, error: detail || 'Sign in again with your authenticator code.' });
      } else {
        setState((s) => ({ ...s, twoFactor: { code, detail } }));
      }
    });
    load();
  }, [load]);

  const community = useMemo(() => {
    const list = state.communities;
    return list.find((c) => c.id === communityId) || list[0] || null;
  }, [state.communities, communityId]);

  useEffect(() => {
    if (community?.currency) F.currency = community.currency;
  }, [community]);

  /** Tower names when this person manages only some towers (tower admin); empty otherwise. */
  const myTowers = useMemo(() => {
    const r = state.roles;
    if (!r || r.is_platform_admin) return [];
    const managerRoles = r.roles.filter((x) => MANAGER_ROLES.includes(x.role));
    if (!managerRoles.length || managerRoles.some((x) => !(x.towers || []).length)) return [];
    return managerRoles.flatMap((x) => x.towers.map((t) => t.name));
  }, [state.roles]);

  /** My roles in the selected community (platform admins have every permission). */
  const access = useMemo(() => {
    const r = state.roles;
    const isPlatform = !!r?.is_platform_admin;
    const mine = (r?.roles || []).filter((x) => x.community_id === community?.id).map((x) => x.role);
    const manager = isPlatform || mine.some((x) => MANAGER_ROLES.includes(x));
    const finance = !manager && mine.some((x) => FINANCE_ROLES.includes(x));
    return {
      roles: mine,
      manager,
      finance,
      readOnly: !manager && !finance,
      canAudit: isPlatform || (r?.roles || []).some((x) => AUDIT_ROLES.includes(x.role)),
    };
  }, [state.roles, community]);

  const topRole = Object.keys(SHORT_ROLE_LABELS).find((k) => access.roles.includes(k));

  const value = {
    ...state,
    access,
    /** Can change data on this page? `billing` = a charge type / bill page (finance may write there). */
    canWrite: (billing = false) => access.manager || (billing && access.finance),
    community,
    isPlatformAdmin: !!state.roles?.is_platform_admin,
    myTowers,
    isTowerAdmin: myTowers.length > 0,
    roleLabel: state.roles?.is_platform_admin
      ? 'Platform admin'
      : myTowers.length
        ? `Tower admin · ${myTowers.join(', ')}`
        : topRole
          ? `${SHORT_ROLE_LABELS[topRole]}${access.readOnly ? ' · read-only' : ''}`
          : 'No role here',
    selectCommunity: (id) => {
      setCommunityId(id);
      try { localStorage.setItem('ga_community', id); } catch { /* ignore */ }
    },
    reloadCommunities: async () => {
      const communities = await api.listAll('/manage/communities/');
      setState((s) => ({ ...s, communities }));
    },
    summaryVersion,
    bumpSummary: () => setSummaryVersion((v) => v + 1),
    notify,
    reload: load,
    logout: async () => {
      try { if (tokens.refresh) await api.post('/auth/logout/', { refresh: tokens.refresh }); } catch { /* ignore */ }
      tokens.clear();
      setState(EMPTY);
    },
  };

  return (
    <SessionContext.Provider value={value}>
      {children}
      {toast && (
        <div key={toast.id} className={`toast${toast.error ? ' error' : ''}`} role="status">
          {toast.error ? '⚠' : '✓'} {toast.message}
        </div>
      )}
    </SessionContext.Provider>
  );
}

export function Badge({ value }) {
  if (!value) return null;
  const [label, tone] = value;
  if (!label) return null;
  return <span className={`badge ${tone || ''}`}>{label}</span>;
}

/** Small spinner shown inside a button while its action runs. */
export function BtnSpinner() {
  return <span className="btn-spin" aria-hidden="true" />;
}

export function Spinner() {
  return <div className="spinner" aria-label="Loading" />;
}

/** Full-page loading: the GlobaCity mark breathing. */
export function BrandLoader() {
  return (
    <div className="brand-loader" aria-label="Loading">
      <img src="./brand/lettermark.svg" width="64" height="64" alt="" />
    </div>
  );
}
