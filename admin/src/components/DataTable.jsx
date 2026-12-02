import { Fragment, useEffect, useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from 'lucide-react';
import { Spinner } from '../session.jsx';

/**
 * The one table used across the dashboard: sorting, pagination, selection, expandable rows and the
 * loading / error / empty states.
 *
 * Columns: { key?, label, render(row, index) -> node, sort?: (row) => value | false, sortKey?: string,
 *            className?, style? }
 *  - Client mode (default): every row is loaded; clicking a header sorts by `sort(row)` (or the rendered text when it
 *    is plain text). `sort: false` turns sorting off for that column.
 *  - Server mode (`server` prop): `rows` is one page; headers with a `sortKey` ask the API to order
 *    (`server.onOrdering('-created_at')`) and the pager uses `server.count`.
 *  - `bare`: no card around the table (when it already sits inside one).
 */
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
const empty = (v) => v === null || v === undefined || v === '';

export function compareValues(a, b) {
  if (empty(a) && empty(b)) return 0;
  if (empty(a)) return 1; // blanks last, whichever direction
  if (empty(b)) return -1;
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  if (typeof a === 'boolean' || typeof b === 'boolean') return Number(a) - Number(b);
  return collator.compare(String(a), String(b));
}

const PAGE_SIZES = [10, 25, 50, 100];
const SIZE_KEY = 'ga_page_size';
const savedSize = () => {
  try { return Number(localStorage.getItem(SIZE_KEY)) || 25; } catch { return 25; }
};

export default function DataTable({
  columns, rows, error, onRetry, empty: emptyState, rowKey = (r) => r.id, onRowClick, rowClassName,
  selection, renderExpanded, server, countLabel = ['item', 'items'], className = '', defaultSort = null, bare = false,
}) {
  const [sort, setSort] = useState(defaultSort); // { key, dir: 'asc' | 'desc' }
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(savedSize);
  const colKey = (c, i) => c.key ?? String(i);

  const sortValue = (c, row) => {
    if (typeof c.sort === 'function') return c.sort(row);
    const v = c.render(row, 0);
    return typeof v === 'string' || typeof v === 'number' ? v : '';
  };
  const sortable = (c) => (server ? !!c.sortKey : c.sort !== false);

  const sorted = useMemo(() => {
    if (!rows || server || !sort) return rows;
    const i = columns.findIndex((c, j) => colKey(c, j) === sort.key);
    if (i < 0) return rows;
    const c = columns[i];
    const dir = sort.dir === 'desc' ? -1 : 1;
    // Blank values stay at the bottom in both directions.
    return rows.map((r) => [r, sortValue(c, r)]).sort(([, a], [, b]) => {
      if (empty(a) || empty(b)) return compareValues(a, b);
      return compareValues(a, b) * dir;
    }).map(([r]) => r);
  }, [rows, sort, columns, server]); // eslint-disable-line react-hooks/exhaustive-deps

  const total = server ? server.count : rows?.length || 0;
  const size = server ? server.pageSize : pageSize;
  const pages = Math.max(1, Math.ceil(total / size));
  const current = server ? server.page : Math.min(page, pages);
  const visible = !sorted ? null : server ? sorted : sorted.slice((current - 1) * size, current * size);

  useEffect(() => { if (!server) setPage(1); }, [sort, rows?.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggleSort = (c, i) => {
    const key = colKey(c, i);
    // asc -> desc -> off
    const next = sort?.key !== key ? { key, dir: 'asc' } : sort.dir === 'asc' ? { key, dir: 'desc' } : null;
    if (server) server.onOrdering(next ? `${next.dir === 'desc' ? '-' : ''}${c.sortKey}` : '');
    setSort(next);
  };
  const goTo = (p) => (server ? server.onPage(p) : setPage(p));
  const changeSize = (n) => {
    try { localStorage.setItem(SIZE_KEY, String(n)); } catch { /* ignore */ }
    if (server?.onPageSize) server.onPageSize(n);
    setPageSize(n);
    setPage(1);
  };

  const pageIds = (visible || []).map(rowKey);
  const allOnPage = selection && pageIds.length > 0 && pageIds.every((id) => selection.selected.has(id));
  const toggleAll = () => {
    const n = new Set(selection.selected);
    pageIds.forEach((id) => (allOnPage ? n.delete(id) : n.add(id)));
    selection.onChange(n);
  };
  const toggleOne = (id) => {
    const n = new Set(selection.selected);
    n.has(id) ? n.delete(id) : n.add(id);
    selection.onChange(n);
  };
  const span = columns.length + (selection ? 1 : 0);

  return (
    <>
      <div className={bare ? undefined : 'card fade-up'}>
        {error && (
          <div className="empty"><div className="error-box">{error}</div>{onRetry && <button className="btn" onClick={onRetry}>Retry</button>}</div>
        )}
        {!error && !rows && <Spinner />}
        {!error && rows && rows.length === 0 && emptyState}
        {!error && rows && rows.length > 0 && (
          <div className="table-wrap">
            <table className={className}>
              <thead>
                <tr>
                  {selection && (
                    <th className="sel">
                      <input type="checkbox" aria-label="Select all on this page" checked={allOnPage} onChange={toggleAll} />
                    </th>
                  )}
                  {columns.map((c, i) => {
                    const key = colKey(c, i);
                    const on = sort?.key === key;
                    if (!sortable(c) || !c.label) return <th key={key} className={c.className} style={c.style}>{c.label}</th>;
                    const Icon = !on ? ArrowUpDown : sort.dir === 'asc' ? ArrowUp : ArrowDown;
                    return (
                      <th key={key} className={`${c.className || ''} sortable${on ? ' sorted' : ''}`} style={c.style}
                        aria-sort={on ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                        <button type="button" className="th-sort" onClick={() => toggleSort(c, i)}>
                          {c.label}<Icon size={12} />
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {visible.map((row, idx) => {
                  const id = rowKey(row);
                  const expanded = renderExpanded?.(row);
                  const picked = selection?.selected.has(id);
                  return (
                    <Fragment key={id ?? idx}>
                      <tr className={[picked ? 'is-selected' : '', rowClassName?.(row) || ''].join(' ').trim() || undefined}
                        style={{ animationDelay: `${Math.min(idx, 15) * 18}ms`, cursor: onRowClick ? 'pointer' : 'default' }}
                        onClick={onRowClick ? () => onRowClick(row) : undefined}>
                        {selection && (
                          <td className="sel" onClick={(e) => e.stopPropagation()}>
                            <input type="checkbox" aria-label="Select" checked={!!picked} onChange={() => toggleOne(id)} />
                          </td>
                        )}
                        {columns.map((c, i) => <td key={colKey(c, i)} className={c.className} style={c.style}>{c.render(row, idx)}</td>)}
                      </tr>
                      {expanded && <tr className="row-detail"><td colSpan={span}>{expanded}</td></tr>}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {!error && total > 0 && (bare ? pages > 1 : true) && (
        <Pagination page={current} pages={pages} total={total} size={size} countLabel={countLabel}
          onPage={goTo} onSize={changeSize} />
      )}
    </>
  );
}

/** Page numbers with ellipses: 1 … 4 5 [6] 7 8 … 20 */
function pageList(page, pages) {
  const out = [];
  for (let p = 1; p <= pages; p++) {
    if (p === 1 || p === pages || Math.abs(p - page) <= 1) out.push(p);
    else if (out[out.length - 1] !== '…') out.push('…');
  }
  return out;
}

export function Pagination({ page, pages, total, size, countLabel = ['item', 'items'], onPage, onSize }) {
  const from = (page - 1) * size + 1;
  const to = Math.min(page * size, total);
  return (
    <div className="pager">
      <span className="count">
        {pages > 1 ? `${from.toLocaleString()}–${to.toLocaleString()} of ` : ''}
        {total.toLocaleString()} {total === 1 ? countLabel[0] : countLabel[1]}
      </span>
      {onSize && total > PAGE_SIZES[0] && (
        <label className="pager-size">
          <span>Rows</span>
          <select value={size} onChange={(e) => onSize(Number(e.target.value))} aria-label="Rows per page">
            {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
      )}
      {pages > 1 && (
        <nav className="pager-pages" aria-label="Pages">
          <button type="button" className="pg" disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Previous page"><ChevronLeft size={15} /></button>
          {pageList(page, pages).map((p, i) => (p === '…'
            ? <span key={`e${i}`} className="pg-gap">…</span>
            : <button type="button" key={p} className={`pg${p === page ? ' active' : ''}`} aria-current={p === page ? 'page' : undefined} onClick={() => onPage(p)}>{p}</button>))}
          <button type="button" className="pg" disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Next page"><ChevronRight size={15} /></button>
        </nav>
      )}
    </div>
  );
}
