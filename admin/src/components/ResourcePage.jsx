import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Building2, Pencil, Plus, Search, Trash2, X, Zap } from 'lucide-react';
import { api } from '../api.js';
import { iconFor } from '../icons.js';
import { R } from '../resources.js';
import { Badge, Spinner, useSession, BtnSpinner } from '../session.jsx';
import Form from './Form.jsx';
import QuickAddFlats from './QuickAddFlats.jsx';
import BuildingDesigner from './BuildingDesigner.jsx';
import { MembershipPanel } from './Residents.jsx';

/** Extra detail-drawer sections for some pages (shown between the details and the action buttons). */
const PANELS = { residents: MembershipPanel };

const itemUrl = (spec, item, suffix) => {
  const id = item[spec.idKey || 'id'];
  if (suffix && suffix.startsWith('/')) return suffix.replace('{id}', id);
  return `${spec.path}${id}/${suffix || ''}`;
};

export default function ResourcePage() {
  const { key } = useParams();
  const spec = R[key];
  if (!spec) return <div className="empty">Unknown page.</div>;
  return <ResourceList key={key} spec={spec} />;
}

function ResourceList({ spec }) {
  const session = useSession();
  const { community, isTowerAdmin, notify, bumpSummary, reloadCommunities, selectCommunity } = session;
  // Auditors / board members only read; finance admins write only on billing pages.
  const writable = session.canWrite(!!spec.billing);
  const [params, setParams] = useSearchParams();
  const filterIdx = Number(params.get('f') || 0);
  const tower = params.get('t') || '';
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const [towers, setTowers] = useState([]);
  const [selected, setSelected] = useState(new Set());
  const [deleting, setDeleting] = useState(false);
  // {mode: 'detail'|'create'|'edit'|'action'|'plan', item, action, startIn, preset}
  const [drawer, setDrawer] = useState(null);
  const Icon = iconFor(spec.key);
  const idOf = (item) => item[spec.idKey || 'id'];

  const updateParam = (k, v) => {
    const next = new URLSearchParams(params);
    v === '' || v === null || v === undefined ? next.delete(k) : next.set(k, v);
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const t = setTimeout(() => setQuery(search.trim()), 350);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    if (!spec.towerFilter || !community) return;
    api.listAll('/manage/towers/', { community: community.id }).then(setTowers).catch(() => setTowers([]));
  }, [spec, community]);

  const load = useCallback(async () => {
    setItems(null);
    setError(null);
    setSelected(new Set());
    try {
      const q = {
        ...(spec.filterByCommunity === false || !community ? {} : { community: community.id }),
        ...(spec.filters ? spec.filters[filterIdx]?.[1] : {}),
        ...(tower && spec.towerFilter ? { [spec.towerFilter]: tower } : {}),
        ...(query ? { search: query } : {}),
      };
      const list = await api.listAll(spec.path, q);
      // Optional third filter element: a check the API can't do (e.g. "lease ends within 30 days").
      const keep = spec.filters?.[filterIdx]?.[2];
      setItems(keep ? list.filter(keep) : list);
    } catch (e) {
      setError(e.message);
    }
  }, [spec, community, filterIdx, tower, query]);

  useEffect(() => { load(); }, [load]);

  const changed = () => {
    setDrawer(null);
    bumpSummary();
    load();
  };

  const canCreate = writable && spec.canCreate !== false && spec.fields && !(isTowerAdmin && spec.communityOnlyCreate);
  const canEdit = writable && spec.canEdit !== false && spec.fields;
  const canDelete = writable && spec.canDelete !== false;
  const quickAdd = writable && spec.quickAdd;
  const canBulk = canDelete && spec.bulkDelete !== false;
  const selectedTower = towers.find((t) => t.id === tower);

  const allIds = useMemo(() => (items || []).map(idOf), [items]); // eslint-disable-line react-hooks/exhaustive-deps
  const allSelected = allIds.length > 0 && allIds.every((id) => selected.has(id));
  const toggle = (id) => setSelected((s) => {
    const n = new Set(s);
    n.has(id) ? n.delete(id) : n.add(id);
    return n;
  });

  const bulkDelete = async () => {
    const n = selected.size;
    const warn = spec.key === 'towers' ? '\n\nDeleting a tower also deletes all its flats and residents.' : '';
    if (!window.confirm(`Delete ${n} ${n === 1 ? 'item' : 'items'} from ${spec.title}? This cannot be undone.${warn}`)) return;
    setDeleting(true);
    try {
      const res = await api.post(`${spec.path}bulk-delete/`, { ids: [...selected] });
      notify(`Deleted ${res.deleted} ${res.deleted === 1 ? 'item' : 'items'}`);
      bumpSummary();
      load();
    } catch (e) {
      notify(e.message, true);
    } finally {
      setDeleting(false);
    }
  };

  const [designer, setDesigner] = useState(null); // { tower, preset }
  // "Add flats" opens the full-screen building designer; "view" shows the existing building in the drawer.
  const openPlan = (item, startIn, preset) => (startIn === 'plan'
    ? (setDrawer(null), setDesigner({ tower: item || null, preset }))
    : setDrawer({ mode: 'plan', item, startIn, preset }));

  return (
    <>
      <div className="page-head">
        <span className="page-icon"><Icon size={22} /></span>
        <div className="grow">
          <h1>{spec.title}{!writable && <span className="badge plain" style={{ marginLeft: 10, verticalAlign: 'middle' }}>Read-only</span>}</h1>
          {spec.empty && <p className="muted" style={{ margin: '2px 0 0' }}>{spec.empty}</p>}
        </div>
        {quickAdd && (
          <>
            <button className="btn" onClick={() => openPlan(selectedTower, 'view')}><Building2 size={15} /> Building plan</button>
            <button className="btn primary" onClick={() => openPlan(selectedTower, 'plan')}><Zap size={15} /> Design flats</button>
          </>
        )}
        {spec.key === 'towers' && writable && (
          <button className="btn primary" onClick={() => setDesigner({ tower: null })}><Building2 size={15} /> Design a building</button>
        )}
        {canCreate && (
          <button className={`btn ${spec.quickAdd || spec.key === 'towers' ? '' : 'primary'}`} onClick={() => setDrawer({ mode: 'create' })}>
            <Plus size={16} /> {spec.createLabel || 'Add'}
          </button>
        )}
      </div>

      <div className="toolbar">
        {spec.filters && spec.filters.length > 1 && (
          <div className="chips">
            {spec.filters.map(([label], i) => (
              <button key={label} className={`chip-btn${i === filterIdx ? ' active' : ''}`} onClick={() => updateParam('f', i || '')}>
                {label}
              </button>
            ))}
          </div>
        )}
        {spec.towerFilter && towers.length > 0 && (
          <select value={tower} onChange={(e) => updateParam('t', e.target.value)} aria-label="Tower">
            <option value="">All towers</option>
            {towers.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        )}
        {spec.searchable !== false && (
          <div className="search-box">
            <Search size={16} />
            <input type="search" placeholder={`Search ${spec.title.toLowerCase()}…`} value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
        )}
      </div>

      {canBulk && selected.size > 0 && (
        <div className="bulk-bar">
          <b>{selected.size} selected</b>
          <span style={{ flex: 1 }} />
          <button className="btn danger sm" disabled={deleting} onClick={bulkDelete}>{deleting ? <><BtnSpinner /> Deleting…</> : <><Trash2 size={14} /> Delete selected</>}</button>
          <button className="btn ghost sm" style={{ color: '#fff' }} onClick={() => setSelected(new Set())}><X size={14} /> Clear</button>
        </div>
      )}

      <div className="card fade-up">
        {error && <div className="empty"><div className="error-box">{error}</div><button className="btn" onClick={load}>Retry</button></div>}
        {!error && items === null && <Spinner />}
        {!error && items && items.length === 0 && (
          <div className="empty">
            <div className="empty-ic"><Icon size={28} /></div>
            <h3>Nothing here yet</h3>
            {quickAdd && (
              <button className="btn primary" style={{ marginTop: 10 }} onClick={() => openPlan(selectedTower, 'plan')}>
                <Zap size={15} /> Quick add flats
              </button>
            )}
            {!quickAdd && canCreate && (
              <button className="btn primary" style={{ marginTop: 10 }} onClick={() => setDrawer({ mode: 'create' })}>
                <Plus size={15} /> {spec.createLabel || 'Add'}
              </button>
            )}
          </div>
        )}
        {!error && items && items.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {canBulk && (
                    <th className="sel">
                      <input type="checkbox" aria-label="Select all" checked={allSelected}
                        onChange={() => setSelected(allSelected ? new Set() : new Set(allIds))} />
                    </th>
                  )}
                  {spec.columns.map((c, i) => <th key={i}>{c.label}</th>)}
                </tr>
              </thead>
              <tbody>
                {items.map((item, idx) => {
                  const id = idOf(item);
                  return (
                    <tr key={id ?? idx} className={selected.has(id) ? 'is-selected' : ''}
                      style={{ animationDelay: `${Math.min(idx, 15) * 18}ms` }}
                      onClick={() => setDrawer({ mode: 'detail', item })}>
                      {canBulk && (
                        <td className="sel" onClick={(e) => e.stopPropagation()}>
                          <input type="checkbox" aria-label="Select" checked={selected.has(id)} onChange={() => toggle(id)} />
                        </td>
                      )}
                      {spec.columns.map((c, i) => (
                        <td key={i}>
                          {c.badge ? <Badge value={c.badge(item)} /> : (
                            <>
                              <div>{c.value(item) || (i === 0 ? '—' : '')}</div>
                              {c.sub && c.sub(item) ? <div className="sub">{c.sub(item)}</div> : null}
                            </>
                          )}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {items && items.length > 0 && <p className="count" style={{ marginTop: 10 }}>{items.length} {items.length === 1 ? 'item' : 'items'}</p>}

      {drawer && (
        <Drawer
          title={drawer.mode === 'plan' ? (drawer.item ? `${drawer.item.name} · building plan` : 'Building plan')
            : drawer.mode === 'create' ? (spec.createLabel || `Add ${spec.title.toLowerCase()}`)
              : drawer.mode === 'action' ? drawer.action.label
                : drawer.mode === 'edit' ? `Edit ${spec.titleOf(drawer.item)}` : spec.titleOf(drawer.item)}
          wide={drawer.mode === 'plan'}
          onClose={() => { if (drawer.mode === 'plan') { bumpSummary(); load(); } setDrawer(null); }}
        >
          {drawer.mode === 'plan' && (
            <QuickAddFlats tower={drawer.item} startIn={drawer.startIn} preset={drawer.preset}
              onDesign={(t) => openPlan(t, 'plan')}
              onDone={() => { bumpSummary(); load(); }}
              onCancel={() => { load(); setDrawer(drawer.item && spec.key === 'towers' ? { mode: 'detail', item: drawer.item } : null); }} />
          )}
          {drawer.mode === 'detail' && (
            <Detail spec={spec} item={drawer.item} canEdit={canEdit} canDelete={canDelete} canAct={writable}
              onEdit={() => setDrawer({ mode: 'edit', item: drawer.item })}
              onAction={(action) => (action.custom
                ? openPlan(drawer.item, action.custom === 'plan' ? 'view' : 'plan')
                : setDrawer({ mode: 'action', item: drawer.item, action, fields: fieldsOf(action, drawer.item) }))}
              onDone={changed} />
          )}
          {(drawer.mode === 'create' || drawer.mode === 'edit') && (
            <Form
              fields={spec.fields.filter((f) => !(drawer.mode === 'edit' && f.createOnly))}
              initial={drawer.mode === 'edit' ? drawer.item : null}
              submitLabel={drawer.mode === 'edit' ? 'Save changes' : (spec.createLabel || 'Create')}
              onCancel={() => setDrawer(drawer.mode === 'edit' ? { mode: 'detail', item: drawer.item } : null)}
              onSubmit={async (values) => {
                if (drawer.mode === 'edit') {
                  await api.patch(itemUrl(spec, drawer.item), values);
                  if (spec.key === 'platform-communities') await reloadCommunities();
                  notify('Saved');
                  changed();
                  return;
                }
                // Fields starting with "_" are form-only extras (e.g. flats per floor for a new tower).
                const extras = Object.fromEntries(Object.entries(values).filter(([k]) => k.startsWith('_')));
                const clean = Object.fromEntries(Object.entries(values).filter(([k]) => !k.startsWith('_')));
                const body = spec.sendCommunity === false || !community ? clean : { community: community.id, ...clean };
                const created = await api.post(spec.path, body);
                if (spec.key === 'towers' && extras._flats_per_floor > 0 && created.floors > 0) {
                  // Show the building plan first; nothing is created until the admin confirms.
                  notify(`${created.name} created. Check the flats below, then create them.`);
                  bumpSummary();
                  load();
                  openPlan(created, 'plan', { from: 1, to: created.floors, perFloor: extras._flats_per_floor, numbering: extras._numbering });
                  return;
                }
                let msg = spec.createSuccess || 'Created';
                if (spec.key === 'platform-communities') {
                  // A new building complex: make it selectable at once and switch to it.
                  await reloadCommunities();
                  selectCommunity(created.id);
                  msg = `${created.name} created. You're now managing it: add its towers and flats next.`;
                }
                notify(msg);
                changed();
              }}
            />
          )}
          {drawer.mode === 'action' && (
            <Form
              fields={drawer.fields}
              initial={drawer.item}
              intro={drawer.action.intro ? drawer.action.intro(drawer.item) : undefined}
              submitLabel={drawer.action.label}
              onCancel={() => setDrawer({ mode: 'detail', item: drawer.item })}
              onSubmit={async (values) => {
                const res = await performAction(spec, drawer.item, drawer.action, values, community);
                if (res === CANCELLED) return;
                notify(successText(drawer.action, res, drawer.item));
                changed();
              }}
            />
          )}
        </Drawer>
      )}
      {designer && (
        <BuildingDesigner tower={designer.tower} preset={designer.preset} onClose={() => setDesigner(null)}
          onDone={() => { setDesigner(null); bumpSummary(); load(); }} />
      )}
    </>
  );
}

async function runAction(spec, item, action, values, community) {
  const body = { ...(action.body ? action.body(item) : {}), ...values };
  if (action.sendCommunity && community) body.community = community.id;
  const url = itemUrl(spec, item, action.path);
  return action.method === 'patch' ? api.patch(url, body) : api.post(url, body);
}

/** Action form fields: a list, or a function of the row (e.g. only tenants get lease dates). */
const fieldsOf = (action, item) => (typeof action.fields === 'function' ? action.fields(item) : action.fields);
const successText = (action, res, item) => (typeof action.success === 'function'
  ? action.success(res, item) : action.success || `${action.label}: done`);
const CANCELLED = Symbol('cancelled');

/**
 * Runs an action. With `retryOn: {code, confirm(err, item), body}`, a refusal with that code (e.g. unpaid dues)
 * asks the admin to confirm and sends the request again with `body` added. Returns CANCELLED if they say no.
 */
async function performAction(spec, item, action, values, community) {
  try {
    return await runAction(spec, item, action, values, community);
  } catch (e) {
    const r = action.retryOn;
    const codes = [e.code, ...[].concat(e.data?.code ?? [])];
    if (!r || !codes.includes(r.code)) throw e;
    if (!window.confirm(r.confirm(e, item))) return CANCELLED;
    return runAction(spec, item, action, { ...values, ...r.body }, community);
  }
}

function Detail({ spec, item, canEdit, canDelete, canAct, onEdit, onAction, onDone }) {
  const { notify, community } = useSession();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const details = spec.details ? spec.details(item) : spec.columns.filter((c) => c.label && c.value).map((c) => [c.label, c.value(item)]);
  const actions = canAct ? (spec.actions || []).filter((a) => !a.visible || a.visible(item)) : [];
  const badges = spec.badges ? spec.badges(item).filter((b) => b && b[0]) : [];
  const notices = spec.notices ? spec.notices(item) : [];
  const Panel = PANELS[spec.key];

  const run = async (fn, success, label = true) => {
    setBusy(label);
    setError(null);
    try {
      const res = await fn();
      if (res === CANCELLED) { setBusy(false); return; }
      notify(typeof success === 'function' ? success(res) : success);
      onDone();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  return (
    <>
      {error && <div className="error-box">{error}</div>}
      {badges.length > 0 && (
        <div className="row" style={{ marginBottom: 14 }}>{badges.map((b) => <Badge key={b[0]} value={b} />)}</div>
      )}
      {notices.map(([tone, text]) => <div key={text} className={`notice ${tone || 'info'}`}>{text}</div>)}
      <dl className="details">
        {details.filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== '').map(([k, v]) => (
          <div key={k} style={{ display: 'contents' }}>
            <dt>{k}</dt>
            <dd>{String(v)}</dd>
          </div>
        ))}
      </dl>
      {Panel && <Panel item={item} canAct={canAct} onDone={onDone} />}
      <div className="actions">
        {actions.map((a) => (
          <button key={a.label} className={`btn ${a.tone || 'primary'}`} disabled={busy}
            onClick={() => {
              if (a.fields || a.custom) return onAction(a);
              if (a.confirm && !window.confirm(a.confirm)) return undefined;
              return run(() => performAction(spec, item, a, {}, community), (res) => successText(a, res, item), a.label);
            }}>
            {busy === a.label && <BtnSpinner />}
            {a.custom === 'plan' && <Building2 size={15} />}{a.custom === 'quickFlats' && <Zap size={15} />}{a.label}
          </button>
        ))}
        {canEdit && <button className="btn" disabled={busy} onClick={onEdit}><Pencil size={15} /> Edit</button>}
        {canDelete && (
          <button className="btn danger" disabled={busy}
            onClick={() => {
              const warn = spec.key === 'towers' ? '\n\nThis also deletes all its flats and residents.' : '';
              if (window.confirm(`Delete "${spec.titleOf(item)}"? This cannot be undone.${warn}`)) {
                run(() => api.del(itemUrl(spec, item)), 'Deleted', 'delete');
              }
            }}>
            {busy === 'delete' ? <><BtnSpinner /> Deleting…</> : <><Trash2 size={15} /> Delete</>}
          </button>
        )}
      </div>
    </>
  );
}

export function Drawer({ title, subtitle, onClose, children, wide = false }) {
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label={title} style={wide ? { width: 'min(760px, 100%)' } : undefined}>
        <div className="drawer-head">
          <div className="grow">
            <h2>{title}</h2>
            {subtitle && <div className="muted small">{subtitle}</div>}
          </div>
          <button className="btn ghost" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div className="drawer-body">{children}</div>
      </aside>
    </>
  );
}
