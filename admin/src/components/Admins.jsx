import { useCallback, useEffect, useMemo, useState } from 'react';
import { KeyRound, Pencil, Plus, Search, ShieldCheck, Trash2, UserCog, X } from 'lucide-react';
import { api } from '../api.js';
import { F } from '../resources.js';
import { BtnSpinner, ROLE_LABELS, useSession } from '../session.jsx';
import DataTable from './DataTable.jsx';
import PhoneInput, { phoneProblem } from './PhoneInput.jsx';
import { Drawer } from './ResourcePage.jsx';
import { confirmDialog } from './ConfirmDialog.jsx';

/** Dashboard roles a platform admin can grant, with what each one may do. */
const ROLES = [
  ['admin', 'Full control of the community or towers, including staff'],
  ['manager', 'Day-to-day management: residents, bills, notices, tickets, guards'],
  ['finance', 'Bills, payments and charge types; everything else read-only'],
  ['auditor', 'Read-only, including the audit log'],
  ['committee', 'Board / committee member: read-only'],
];

const accessText = (a) => (a.is_platform_admin ? 'Platform admin' : a.access.map((g) => g.community_name).join(', '));

/** How someone can sign in. A phone code always works; a password is an extra option. */
const signInMethods = (a) => ['Phone code', a.has_password && 'Password'].filter(Boolean);

const scopeText = (g) => (g.tower_names?.length ? g.tower_names.join(', ') : 'Whole community');

/** Platform admins: create admins and choose exactly which communities / towers each one manages. */
export default function Admins() {
  const { notify, user: me, community } = useSession();
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [allCommunities, setAllCommunities] = useState(false);
  const scopeId = allCommunities ? null : community?.id;
  const [drawer, setDrawer] = useState(null); // { mode: 'create' } | { mode: 'edit', item }

  useEffect(() => {
    const t = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const params = { ...(query ? { search: query } : {}), ...(scopeId ? { community: scopeId } : {}) };
      setItems(await api.listAll('/platform/admins/', params));
    } catch (e) {
      setError(e.message);
    }
  }, [query, scopeId]);

  useEffect(() => { load(); }, [load]);

  const columns = useMemo(() => [
    {
      key: 'name', label: 'Admin', sort: (a) => a.full_name || a.phone,
      render: (a) => (
        <>
          <strong>{a.full_name || a.phone}</strong>{a.id === me?.id && <span className="muted small"> (you)</span>}
          <div className="muted small">{a.phone}{a.email ? ` · ${a.email}` : ''}</div>
          {!a.is_active && <span className="badge danger">Disabled</span>}
        </>
      ),
    },
    {
      key: 'access', label: 'Can manage', sort: accessText,
      render: (a) => (
        <>
          {a.is_platform_admin && <div><span className="badge primary">Platform admin · all communities</span></div>}
          {a.access.map((g) => (
            <div key={g.id} className="small" style={{ marginTop: 3 }}>
              <strong>{g.community_name}</strong> · {ROLE_LABELS[g.role] || g.role}
              <span className="muted"> · {scopeText(g)}</span>
            </div>
          ))}
        </>
      ),
    },
    {
      key: 'signin', label: 'Can sign in with', sort: (a) => signInMethods(a).length + (a.two_factor_enabled ? 1 : 0),
      render: (a) => (
        <div className="chips tight">
          {signInMethods(a).map((m) => <span key={m} className="badge plain">{m}</span>)}
          {a.two_factor_enabled && <span className="badge success">2FA on</span>}
        </div>
      ),
    },
    { key: 'last', label: 'Last login', className: 'small muted', sort: (a) => a.last_login || '', render: (a) => (a.last_login ? F.date(a.last_login) : 'Never') },
  ], [me]);

  return (
    <>
      <div className="page-head">
        <span className="page-icon"><UserCog size={22} /></span>
        <div className="grow">
          <h1>Admins &amp; access</h1>
          <p className="muted" style={{ margin: '2px 0 0' }}>
            Create admins and choose what each one manages: one or more communities, or only some towers.
          </p>
        </div>
        <button className="btn primary" onClick={() => setDrawer({ mode: 'create' })}><Plus size={16} /> Add admin</button>
      </div>

      <div className="toolbar">
        <div className="search-box">
          <Search size={16} />
          <input type="search" placeholder="Search by name, phone or email…" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div className="chips">
          <button type="button" className={`chip-btn${allCommunities ? '' : ' active'}`} onClick={() => setAllCommunities(false)}>
            {community?.name || 'This community'}
          </button>
          <button type="button" className={`chip-btn${allCommunities ? ' active' : ''}`} onClick={() => setAllCommunities(true)}>
            All communities
          </button>
        </div>
      </div>

      <DataTable columns={columns} rows={items} error={error} onRetry={load} countLabel={['admin', 'admins']}
        onRowClick={(a) => setDrawer({ mode: 'edit', item: a })}
        empty={(
          <div className="empty">
            <div className="empty-ic"><UserCog size={28} /></div>
            <h3>{query ? 'No admins match your search' : scopeId ? `No admins for ${community?.name} yet` : 'No admins yet'}</h3>
            {!query && <p className="muted">Use <b>Add admin</b> above to give someone access.</p>}
          </div>
        )} />

      {drawer && (
        <Drawer title={drawer.mode === 'edit' ? `Edit ${drawer.item.full_name || drawer.item.phone}` : 'Add admin'}
          subtitle="They sign in to this dashboard and see only what you grant here." onClose={() => setDrawer(null)}>
          <AdminForm item={drawer.item} isMe={drawer.item?.id === me?.id} onCancel={() => setDrawer(null)}
            onSaved={(msg) => { notify(msg); setDrawer(null); load(); }} />
        </Drawer>
      )}
    </>
  );
}

function AdminForm({ item, isMe, onSaved, onCancel }) {
  const { community } = useSession();
  const editing = !!item;
  const [form, setForm] = useState(() => ({
    full_name: item?.full_name || '',
    phone: item?.phone || '',
    email: item?.email || '',
    password: '',
    is_platform_admin: !!item?.is_platform_admin,
    is_active: item ? item.is_active : true,
  }));
  const [grants, setGrants] = useState(() => (item?.access || []).map((g) => ({
    key: g.id, community: g.community, role: g.role, towers: g.towers.map(String),
  })));
  const [communities, setCommunities] = useState(null);
  const [towers, setTowers] = useState({}); // community id -> towers
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null); // 'save' | 'delete'
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  useEffect(() => {
    api.listAll('/platform/communities/').then(setCommunities).catch((e) => setError(e.message));
  }, []);

  const neededCommunities = useMemo(() => [...new Set(grants.map((g) => g.community).filter(Boolean))], [grants]);
  useEffect(() => {
    for (const id of neededCommunities) {
      if (towers[id]) continue;
      api.listAll('/manage/towers/', { community: id })
        .then((list) => setTowers((t) => ({ ...t, [id]: list })))
        .catch(() => setTowers((t) => ({ ...t, [id]: [] })));
    }
  }, [neededCommunities, towers]);

  const updateGrant = (i, patch) => setGrants((gs) => gs.map((g, j) => (j === i ? { ...g, ...patch } : g)));
  const addGrant = () => setGrants((gs) => [...gs, { key: `new-${Date.now()}`, community: '', role: 'admin', towers: [] }]);

  const save = async (e) => {
    e.preventDefault();
    setError(null);
    if (!form.full_name.trim() || !form.phone.trim()) return setError('Name and phone are required.');
    if (phoneProblem(form.phone)) return setError(phoneProblem(form.phone));
    if (grants.some((g) => !g.community)) return setError('Pick a community for each access row, or remove the empty row.');
    if (!form.is_platform_admin && !grants.length) return setError('Add at least one community they can manage.');
    const body = {
      full_name: form.full_name.trim(),
      phone: form.phone.replace(/\s+/g, ''),
      email: form.email.trim() || null,
      is_platform_admin: form.is_platform_admin,
      is_active: form.is_active,
      access: grants.map((g) => ({ community: g.community, role: g.role, towers: g.towers })),
      ...(form.password ? { password: form.password } : {}),
    };
    setBusy('save');
    try {
      if (editing) await api.patch(`/platform/admins/${item.id}/`, body);
      else await api.post('/platform/admins/', body);
      onSaved(editing ? 'Admin updated' : `${body.full_name} can now sign in to the dashboard`);
    } catch (err) {
      setError(err.message);
      setBusy(null);
    }
  };

  const remove = async () => {
    const ok = await confirmDialog({
      title: `Remove dashboard access for ${item.full_name || item.phone}?`, tone: 'danger', confirmLabel: 'Remove access',
      message: 'They are signed out of the dashboard. Their resident or guard roles stay.',
    });
    if (!ok) return;
    setBusy('delete');
    try {
      await api.del(`/platform/admins/${item.id}/`);
      onSaved('Access removed');
    } catch (err) {
      setError(err.message);
      setBusy(null);
    }
  };

  return (
    <form onSubmit={save}>
      {error && <div className="error-box">{error}</div>}
      <fieldset disabled={!!busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
        <label className="field"><span>Full name *</span>
          <input type="text" value={form.full_name} onChange={(e) => set('full_name', e.target.value)} /></label>
        <div className="field"><span>Phone *</span>
          <PhoneInput value={form.phone} onChange={(v) => set('phone', v)} defaultCountry={community?.country} />
          <small className="hint">They can sign in with a code sent to this number.</small></div>
        <label className="field"><span>Email</span>
          <input type="text" value={form.email} onChange={(e) => set('email', e.target.value)} /></label>
        <label className="field"><span><KeyRound size={13} /> {editing && item.has_password ? 'New password' : 'Password'}</span>
          <input type="password" autoComplete="new-password" value={form.password} onChange={(e) => set('password', e.target.value)}
            placeholder={editing && item.has_password ? 'Leave empty to keep the current password' : 'Optional, at least 8 characters'} />
          <small className="hint">For signing in with phone + password. Share it with them privately.</small></label>

        <label className="check">
          <input type="checkbox" checked={form.is_platform_admin} disabled={isMe}
            onChange={(e) => set('is_platform_admin', e.target.checked)} />
          <span>Platform admin<small className="hint">Every community, plus creating communities and admins.{isMe ? ' You can\'t remove this from yourself.' : ''}</small></span>
        </label>
        {editing && !isMe && (
          <label className="check">
            <input type="checkbox" checked={!form.is_active} onChange={(e) => set('is_active', !e.target.checked)} />
            <span>Disable this account<small className="hint">They are signed out and can't sign in until enabled again.</small></span>
          </label>
        )}

        <h3 style={{ margin: '18px 0 4px' }}>Can manage</h3>
        <p className="muted small" style={{ marginTop: 0 }}>
          Add one row per community. Leave towers empty for the whole community, or pick towers to limit them.
        </p>
        {grants.map((g, i) => {
          const list = towers[g.community];
          return (
            <div key={g.key} className="card card-pad" style={{ marginBottom: 10, padding: 14 }}>
              <div className="row" style={{ alignItems: 'flex-end' }}>
                <label className="field grow" style={{ marginBottom: 0, minWidth: 180 }}><span>Community</span>
                  <select value={g.community} onChange={(e) => updateGrant(i, { community: e.target.value, towers: [] })} disabled={!communities}>
                    <option value="">{communities ? '— Select —' : 'Loading…'}</option>
                    {communities?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select></label>
                <label className="field" style={{ marginBottom: 0, minWidth: 170 }}><span>Role</span>
                  <select value={g.role} onChange={(e) => updateGrant(i, { role: e.target.value })}>
                    {ROLES.map(([r]) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
                  </select></label>
                <button type="button" className="btn ghost sm" title="Remove" onClick={() => setGrants((gs) => gs.filter((_, j) => j !== i))}><X size={15} /></button>
              </div>
              <small className="hint muted" style={{ display: 'block', marginTop: 6 }}>{ROLES.find(([r]) => r === g.role)?.[1]}</small>
              {g.community && (
                <div style={{ marginTop: 10 }}>
                  <div className="small" style={{ fontWeight: 600, marginBottom: 6 }}>Towers</div>
                  <div className="chips">
                    <button type="button" className={`chip-btn${g.towers.length ? '' : ' active'}`} onClick={() => updateGrant(i, { towers: [] })}>
                      {g.towers.length ? '' : '✓ '}Whole community
                    </button>
                    {!list && <span className="muted small">Loading towers…</span>}
                    {list?.map((t) => {
                      const id = String(t.id);
                      const on = g.towers.includes(id);
                      return (
                        <button type="button" key={id} className={`chip-btn${on ? ' active' : ''}`}
                          onClick={() => updateGrant(i, { towers: on ? g.towers.filter((x) => x !== id) : [...g.towers, id] })}>
                          {on ? '✓ ' : ''}{t.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          );
        })}
        <button type="button" className="btn sm" onClick={addGrant}><Plus size={14} /> Add community</button>
      </fieldset>

      <div className="row" style={{ marginTop: 18 }}>
        <button className="btn primary" type="submit" disabled={!!busy}>
          {busy === 'save' ? <><BtnSpinner /> Saving…</> : <><ShieldCheck size={15} /> {editing ? 'Save changes' : 'Create admin'}</>}
        </button>
        <button className="btn ghost" type="button" onClick={onCancel} disabled={!!busy}>Cancel</button>
        {editing && !isMe && (
          <button className="btn danger" type="button" style={{ marginLeft: 'auto' }} onClick={remove} disabled={!!busy}>
            {busy === 'delete' ? <><BtnSpinner /> Removing…</> : <><Trash2 size={15} /> Remove access</>}
          </button>
        )}
      </div>
      {editing && <p className="muted small" style={{ marginTop: 10 }}><Pencil size={12} /> Changing someone's access signs them out, so their new access applies at once.</p>}
    </form>
  );
}
