import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import {
  ChevronDown, ChevronLeft, ChevronRight, Copy, Download, RefreshCw, ScrollText, Search, ShieldAlert, ShieldCheck,
} from 'lucide-react';
import { api } from '../api.js';
import { F } from '../resources.js';
import { Spinner, useSession, BtnSpinner } from '../session.jsx';

const PAGE_SIZE = 50;

/** Actions recorded by the backend; detail actions (approve, deny, vote…) are matched by the free list below. */
const ACTIONS = [
  ['create', 'Created'], ['update', 'Updated'], ['delete', 'Deleted'], ['bulk_delete', 'Bulk delete'],
  ['login', 'Signed in'], ['login_failed', 'Failed sign-in'], ['login_2fa', 'Signed in with 2FA'], ['logout', 'Signed out'],
  ['otp_requested', 'Phone code requested'], ['export', 'Export'], ['data_export', 'Personal data export'],
  ['retention_run', 'Retention clean-up'], ['approve', 'Approve'], ['reject', 'Reject'], ['deny', 'Deny'], ['vote', 'Vote'],
];
const ACTION_LABELS = Object.fromEntries(ACTIONS);
const actionTone = (a) => (a === 'login_failed' ? 'danger'
  : ['delete', 'bulk_delete', 'reject', 'deny'].includes(a) ? 'warning'
    : ['login', 'login_2fa', 'logout', 'otp_requested'].includes(a) ? 'info'
      : ['export', 'data_export', 'retention_run'].includes(a) ? 'primary' : '');
const statusTone = (code) => (!code ? '' : code < 300 ? 'success' : code < 400 ? 'info' : code < 500 ? 'warning' : 'danger');

const fullTime = (v) => (v ? new Date(v).toLocaleString(undefined, {
  day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit',
}) : '');

/** Audit log: who did what, in which role, from where and when. Read-only, hash-chained on the server. */
export default function AuditLog() {
  const { community, communities, isPlatformAdmin, notify } = useSession();
  const [filters, setFilters] = useState(() => ({
    community: community?.id || '', action: '', search: '', date_from: '', date_to: '',
  }));
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [exported, setExported] = useState(null); // {sha256, signature, filename, rows}
  const [verify, setVerify] = useState(null); // {ok, checked, broken_at} | {error}
  const [verifying, setVerifying] = useState(false);

  const communityName = useMemo(() => Object.fromEntries(communities.map((c) => [c.id, c.name])), [communities]);

  const setFilter = (k, v) => {
    setFilters((f) => (f[k] === v ? f : { ...f, [k]: v }));
    setPage(1);
  };

  useEffect(() => {
    const t = setTimeout(() => setFilter('search', search.trim()), 350);
    return () => clearTimeout(t);
  }, [search]);

  const load = useCallback(async () => {
    setData(null);
    setError(null);
    setOpen(null);
    try {
      setData(await api.get('/manage/audit-logs/', { ...filters, page, page_size: PAGE_SIZE }));
    } catch (e) {
      setError(e.message);
    }
  }, [filters, page]);

  useEffect(() => { load(); }, [load]);

  const exportCsv = async () => {
    setExporting(true);
    try {
      const { blob, filename, headers } = await api.download('/manage/audit-logs/export/', filters);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      const stamp = new Date().toISOString().slice(0, 10);
      a.href = url;
      a.download = filename === 'download' || filename === 'audit-log.csv' ? `audit-log-${stamp}.csv` : filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setExported({ sha256: headers.get('X-Content-SHA256'), signature: headers.get('X-Signature'), filename: a.download });
      notify('Audit log downloaded');
    } catch (e) {
      notify(e.message, true);
    } finally {
      setExporting(false);
    }
  };

  const runVerify = async () => {
    setVerifying(true);
    try {
      setVerify(await api.get('/manage/audit-logs/verify/'));
    } catch (e) {
      setVerify({ error: e.message });
    } finally {
      setVerifying(false);
    }
  };

  const copy = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      notify('Copied');
    } catch {
      notify('Copy failed: select the text and copy it manually', true);
    }
  };

  const rows = data?.results || [];
  const pages = data ? Math.max(1, Math.ceil(data.count / PAGE_SIZE)) : 1;
  const filtered = Object.entries(filters).some(([k, v]) => v && !(k === 'community' && v === community?.id));

  return (
    <>
      <div className="page-head">
        <span className="page-icon"><ScrollText size={22} /></span>
        <div className="grow">
          <h1>Audit log</h1>
          <p className="muted" style={{ margin: '2px 0 0' }}>
            Who did what, in which role, from which IP address and when. Entries can&apos;t be edited or deleted.
          </p>
        </div>
        <button className="icon-btn" onClick={load} title="Load the latest entries" aria-label="Load the latest entries"><RefreshCw size={16} /></button>
        {isPlatformAdmin && (
          <button className="btn" onClick={runVerify} disabled={verifying}>
            {verifying ? <><BtnSpinner /> Checking…</> : <><ShieldCheck size={15} /> Verify integrity</>}
          </button>
        )}
        <button className="btn primary" onClick={exportCsv} disabled={exporting}>
          {exporting ? <><BtnSpinner /> Exporting…</> : <><Download size={15} /> Export CSV</>}
        </button>
      </div>

      {verify && (verify.error ? <div className="error-box">{verify.error}</div> : verify.ok ? (
        <div className="alert success fade-up"><ShieldCheck size={18} /> Intact: {verify.checked.toLocaleString()} entries checked. No entry was changed or removed.</div>
      ) : (
        <div className="alert danger fade-up" style={{ cursor: 'default', transform: 'none' }}>
          <ShieldAlert size={18} />
          <span>Integrity check failed: the hash chain breaks at entry #{verify.broken_at} ({verify.checked.toLocaleString()} checked).
            An entry at or before this point was changed or removed outside the application.</span>
        </div>
      ))}

      {exported && (
        <div className="info-box fade-up" style={{ display: 'grid', gap: 6 }}>
          <div><b>{exported.filename}</b> downloaded. Keep this SHA-256 checksum to prove the file wasn&apos;t changed:</div>
          {exported.sha256 ? (
            <div className="secret-box">
              <code>{exported.sha256}</code>
              <button type="button" className="btn ghost sm" onClick={() => copy(exported.sha256)} title="Copy checksum"><Copy size={14} /></button>
            </div>
          ) : (
            <div>The server did not send a checksum (X-Content-SHA256 header not readable).</div>
          )}
          {exported.signature && <div className="small">Server signature (HMAC-SHA256): <code style={{ wordBreak: 'break-all' }}>{exported.signature}</code></div>}
        </div>
      )}

      <div className="toolbar">
        <select value={filters.community} onChange={(e) => setFilter('community', e.target.value)} aria-label="Community">
          <option value="">All my communities</option>
          {communities.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <select value={filters.action} onChange={(e) => setFilter('action', e.target.value)} aria-label="Action">
          <option value="">All actions</option>
          {ACTIONS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <label className="date-filter">
          <span>From</span>
          <input type="date" value={filters.date_from} max={filters.date_to || undefined} onChange={(e) => setFilter('date_from', e.target.value)} />
        </label>
        <label className="date-filter">
          <span>To</span>
          <input type="date" value={filters.date_to} min={filters.date_from || undefined} onChange={(e) => setFilter('date_to', e.target.value)} />
        </label>
        <div className="search-box">
          <Search size={16} />
          <input type="search" placeholder="Search person, path or object…" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        {filtered && (
          <button className="btn ghost sm" onClick={() => {
            setSearch('');
            setFilters({ community: community?.id || '', action: '', search: '', date_from: '', date_to: '' });
            setPage(1);
          }}>Clear filters</button>
        )}
      </div>

      <div className="card fade-up">
        {error && <div className="empty"><div className="error-box">{error}</div><button className="btn" onClick={load}>Retry</button></div>}
        {!error && data === null && <Spinner />}
        {!error && data && rows.length === 0 && (
          <div className="empty">
            <div className="empty-ic"><ScrollText size={28} /></div>
            <h3>No entries</h3>
            {filtered && <p>Try clearing the filters.</p>}
          </div>
        )}
        {!error && rows.length > 0 && (
          <div className="table-wrap">
            <table className="audit-table">
              <thead>
                <tr><th>Time</th><th>Who</th><th>Action</th><th>What</th><th>Result</th><th>IP address</th><th /></tr>
              </thead>
              <tbody>
                {rows.map((r, idx) => {
                  const isOpen = open === r.id;
                  return (
                    <Fragment key={r.id}>
                      <tr className={isOpen ? 'is-selected' : ''} style={{ animationDelay: `${Math.min(idx, 15) * 18}ms` }}
                        onClick={() => setOpen(isOpen ? null : r.id)} aria-expanded={isOpen}>
                        <td title={fullTime(r.created_at)}>
                          <div>{F.date(r.created_at)}</div>
                          <div className="sub">#{r.id}</div>
                        </td>
                        <td>
                          <div>{r.actor_label || 'Anonymous'}</div>
                          <div className="sub">{r.actor_roles || '—'}</div>
                        </td>
                        <td>
                          <span className={`badge ${actionTone(r.action)}`}>{ACTION_LABELS[r.action] || F.human(r.action)}</span>
                          {!filters.community && r.community_id && communityName[r.community_id] && (
                            <div className="sub" style={{ marginTop: 4 }}>{communityName[r.community_id]}</div>
                          )}
                        </td>
                        <td>
                          <div>{r.object_type || '—'}</div>
                          {r.object_id && <div className="sub mono">{r.object_id}</div>}
                        </td>
                        <td>{r.status_code ? <span className={`badge ${statusTone(r.status_code)}`}>{r.status_code}</span> : '—'}</td>
                        <td className="mono">{r.ip_address || '—'}</td>
                        <td style={{ width: 40 }}>
                          <ChevronDown size={16} style={{ transition: 'transform .2s', transform: isOpen ? 'rotate(180deg)' : 'none', color: 'var(--muted)' }} />
                        </td>
                      </tr>
                      {isOpen && (
                        <tr className="audit-detail">
                          <td colSpan={7}>
                            <dl className="details" style={{ margin: 0 }}>
                              <dt>When</dt><dd>{fullTime(r.created_at)}</dd>
                              <dt>Request</dt><dd className="mono">{[r.method, r.path].filter(Boolean).join(' ') || '—'}</dd>
                              {r.community_id && <><dt>Community</dt><dd>{communityName[r.community_id] || r.community_id}</dd></>}
                              <dt>Device / browser</dt><dd>{r.user_agent || '—'}</dd>
                              <dt>Details</dt>
                              <dd>
                                {r.details && Object.keys(r.details).length
                                  ? <pre className="json">{JSON.stringify(r.details, null, 2)}</pre> : '—'}
                              </dd>
                              <dt>Entry hash</dt><dd className="mono" style={{ wordBreak: 'break-all' }}>{r.hash}</dd>
                            </dl>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {data && data.count > 0 && (
        <div className="row" style={{ marginTop: 10 }}>
          <p className="count" style={{ margin: 0, flex: 1 }}>
            {((page - 1) * PAGE_SIZE + 1).toLocaleString()}–{Math.min(page * PAGE_SIZE, data.count).toLocaleString()} of {data.count.toLocaleString()} entries
          </p>
          <button className="btn sm" disabled={!data.previous} onClick={() => setPage((p) => p - 1)}><ChevronLeft size={14} /> Newer</button>
          <span className="small muted">Page {page} of {pages}</span>
          <button className="btn sm" disabled={!data.next} onClick={() => setPage((p) => p + 1)}>Older <ChevronRight size={14} /></button>
        </div>
      )}
    </>
  );
}
