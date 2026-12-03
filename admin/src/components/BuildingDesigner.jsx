import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUpToLine, Building2, Check, CircleCheck, CopyPlus, HardHat, Layers,
  Lock, Maximize2, Minus, MousePointerSquareDashed, Plus, RotateCcw, Ruler, Trash2, Undo2, X, ZoomIn, ZoomOut,
} from 'lucide-react';
import { api } from '../api.js';
import { BtnSpinner, useSession } from '../session.jsx';
import { NUMBERING, towerCode } from './QuickAddFlats.jsx';
import { confirmDialog } from './ConfirmDialog.jsx';

/** Flat types: what a cell is, how it is stored (unit_type + bedrooms) and its colour on the plan. */
export const FLAT_TYPES = [
  { id: 'studio', label: 'Studio', short: 'ST', unit_type: 'apartment', bedrooms: 0, color: '#64748b' },
  { id: 'br1', label: '1 Bedroom', short: '1BR', unit_type: 'apartment', bedrooms: 1, color: '#0ea5e9' },
  { id: 'br2', label: '2 Bedroom', short: '2BR', unit_type: 'apartment', bedrooms: 2, color: '#2563eb' },
  { id: 'br3', label: '3 Bedroom', short: '3BR', unit_type: 'apartment', bedrooms: 3, color: '#7c3aed' },
  { id: 'br4', label: '4 Bedroom', short: '4BR', unit_type: 'apartment', bedrooms: 4, color: '#c026d3' },
  { id: 'ph', label: 'Penthouse', short: 'PH', unit_type: 'apartment', bedrooms: 5, color: '#d97706' },
  { id: 'shop', label: 'Shop', short: 'SHOP', unit_type: 'shop', bedrooms: null, color: '#059669' },
  { id: 'office', label: 'Office', short: 'OFF', unit_type: 'office', bedrooms: null, color: '#0f766e' },
];
const TYPE = Object.fromEntries(FLAT_TYPES.map((t) => [t.id, t]));
const MAX_FLOORS = 120;
const MAX_PER_FLOOR = 30;
let seq = 0;
const newCell = (type, extra = {}) => ({ id: `c${++seq}`, type, area: '', name: '', status: 'ready', ...extra });

/** Flat status: only ready flats can be joined by residents. */
export const FLAT_STATUS = [
  { id: 'ready', label: 'Ready', icon: CircleCheck },
  { id: 'under_construction', label: 'Under construction', icon: HardHat },
  { id: 'unavailable', label: 'Not available', icon: Lock },
];
const STATUS = Object.fromEntries(FLAT_STATUS.map((x) => [x.id, x]));

/** The flat type of a saved unit (unit_type + bedrooms), for colouring existing flats. */
const typeOfUnit = (u) => {
  if (u.unit_type === 'shop') return TYPE.shop;
  if (u.unit_type === 'office') return TYPE.office;
  const b = u.bedrooms ?? 2;
  return b >= 5 ? TYPE.ph : b <= 0 ? TYPE.studio : TYPE[`br${b}`];
};
/** Who lives in an existing flat: approved resident > pending request > vacant. */
const OCCUPANCY = {
  occupied: { label: 'Occupied', color: 'var(--success)' },
  pending: { label: 'Request pending', short: 'Pending', color: 'var(--warning)' },
  vacant: { label: 'Vacant', color: 'var(--muted)' },
};
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
/** Column letters: A..Z, then AA, AB... */
const colName = (i) => (i < 26 ? '' : String.fromCharCode(64 + Math.floor(i / 26))) + String.fromCharCode(65 + (i % 26));
/** Flat box widths for zooming; "fit" picks the largest that shows every flat of a floor without scrolling. */
const ZOOM_STEPS = [36, 46, 58, 70, 82, 92, 112];
const MIN_CELL = 36;
const MAX_FIT_CELL = 92;

/** Fresh layout: floors top → bottom, each a row of cells. The ground floor (G) is added below when chosen. */
function layout({ from, to, perFloor, ground, type }) {
  const start = Math.max(1, Number(from) || 1);
  const end = Math.min(Math.max(start, Number(to) || start), start + MAX_FLOORS - 1);
  const per = Math.min(MAX_PER_FLOOR, Math.max(1, Number(perFloor) || 1));
  const floors = [];
  for (let f = end; f >= start; f--) floors.push({ floor: f, cells: Array.from({ length: per }, () => newCell(type)) });
  if (ground !== 'none') {
    floors.push({ floor: 0, cells: Array.from({ length: per }, () => newCell(ground === 'shops' ? 'shop' : type)) });
  }
  return floors;
}

/** Flat numbers from position; renamed cells keep their own name. */
function numberAll(floors, style, code) {
  const make = (NUMBERING.find((n) => n.id === style) || NUMBERING[0]).make;
  const prefix = style === 'code' ? `${code}-` : style === 'codeplain' ? code : '';
  const out = {};
  for (const f of floors) {
    let i = 0;
    for (const c of f.cells) {
      i += 1;
      out[c.id] = c.name || (f.floor === 0 ? `${prefix}G${String(i).padStart(2, '0')}` : make(f.floor, i, code));
    }
  }
  return out;
}

/**
 * Full-screen building designer, like picking seats: build the floors, select flats (click, drag, shift-click,
 * whole floor or whole stack), set their type, size and status, then create everything at once.
 * `tower` = add to an existing tower; null = design a new tower.
 */
export default function BuildingDesigner({ tower: startTower, preset, onClose, onDone }) {
  const { community, notify } = useSession();
  const [towers, setTowers] = useState(startTower ? [startTower] : []);
  const [towerId, setTowerId] = useState(startTower?.id || 'new');
  const givenTower = towers.find((t) => t.id === towerId) || null;
  const isNew = !givenTower;
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [existing, setExisting] = useState(isNew ? [] : null);
  const [occupancy, setOccupancy] = useState({}); // unit id -> { state, names }

  useEffect(() => {
    if (!community) return;
    api.listAll('/manage/towers/', { community: community.id }).then((list) => {
      setTowers(startTower && !list.some((t) => t.id === startTower.id) ? [startTower, ...list] : list);
    }).catch(() => {});
  }, [community, startTower]);
  const [setup, setSetup] = useState({
    from: preset?.from ?? 1, to: preset?.to ?? (givenTower?.floors || 10), perFloor: preset?.perFloor ?? 4,
    style: preset?.numbering ?? 'plain', ground: 'none', type: 'br2',
  });
  const [floors, setFloors] = useState(() => layout(setup));
  const [history, setHistory] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [sel, setSel] = useState(new Set());
  const [anchor, setAnchor] = useState(null); // {r, c} for shift-click / drag
  const dragging = useRef(false);
  const canvasRef = useRef(null);
  const [canvasWidth, setCanvasWidth] = useState(1200);
  const [zoom, setZoom] = useState('fit');
  useEffect(() => {
    const el = canvasRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(([e]) => setCanvasWidth(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const [area, setArea] = useState('');
  const [rename, setRename] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const tCode = isNew ? (code.trim() || towerCode({ name: name || 'T' })) : towerCode(givenTower);

  useEffect(() => {
    if (isNew) { setExisting([]); setOccupancy({}); return; }
    setExisting(null);
    Promise.all([
      api.listAll('/manage/units/', { tower: givenTower.id }),
      api.listAll('/manage/memberships/', { unit__tower: givenTower.id }).catch(() => []),
    ]).then(([units, members]) => {
      const occ = {};
      for (const m of members) {
        if (m.status !== 'approved' && m.status !== 'pending') continue;
        const o = (occ[m.unit] ||= { state: 'pending', names: [] });
        if (m.status === 'approved') { o.state = 'occupied'; if (m.user?.full_name) o.names.push(`${m.user.full_name} (${m.role})`); }
      }
      setOccupancy(occ);
      setExisting(units);
    }).catch((e) => setError(e.message));
  }, [isNew, givenTower?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Start above the existing flats when adding to a tower that already has some.
  useEffect(() => {
    if (!existing?.length || preset) return;
    const top = existing.reduce((m, u) => Math.max(m, u.floor ?? 0), 0);
    applySetup({ from: top + 1, to: Math.max(top + 1, givenTower?.floors || top + 1) }, true);
  }, [existing]); // eslint-disable-line react-hooks/exhaustive-deps

  const existingNumbers = useMemo(() => new Set((existing || []).map((u) => u.number)), [existing]);
  /** Flats already in the tower, by floor (top first): shown under the new floors, read only. */
  const existingFloors = useMemo(() => {
    const by = new Map();
    for (const u of existing || []) {
      const f = u.floor ?? 0;
      if (!by.has(f)) by.set(f, []);
      by.get(f).push(u);
    }
    return [...by.keys()].sort((a, b) => b - a).map((floor) => ({
      floor, units: by.get(floor).sort((a, b) => a.number.localeCompare(b.number, undefined, { numeric: true })),
    }));
  }, [existing]);
  const occOf = (u) => occupancy[u.id]?.state || 'vacant';
  const existingCounts = Object.keys(OCCUPANCY).map((k) => [k, (existing || []).filter((u) => occOf(u) === k).length]);
  const numbers = useMemo(() => numberAll(floors, setup.style, tCode), [floors, setup.style, tCode]);

  // ---------------------------------------------------------------- editing helpers (with undo)

  const commit = useCallback((next) => {
    setHistory((h) => [...h.slice(-49), floors]);
    setFloors(next);
    setDirty(true);
  }, [floors]);

  const undo = useCallback(() => {
    setHistory((h) => {
      if (!h.length) return h;
      setFloors(h[h.length - 1]);
      return h.slice(0, -1);
    });
  }, []);

  async function applySetup(patch, force = false) {
    const next = { ...setup, ...patch };
    setSetup(next);
    if (force || !dirty || await confirmDialog({
      title: 'Rebuild the layout?', message: 'Your edits to individual flats will be lost.', tone: 'warning',
      confirmLabel: 'Rebuild', cancelLabel: 'Keep my edits',
    })) {
      setFloors(layout(next));
      setHistory([]);
      setDirty(false);
      setSel(new Set());
    }
  }

  const mapSelected = (fn) => commit(floors.map((f) => ({ ...f, cells: f.cells.map((c) => (sel.has(c.id) ? fn(c) : c)) })));

  const cellAt = (r, c) => floors[r]?.cells[c];
  const rect = (a, b) => {
    const ids = new Set();
    for (let r = Math.min(a.r, b.r); r <= Math.max(a.r, b.r); r++) {
      for (let c = Math.min(a.c, b.c); c <= Math.max(a.c, b.c); c++) {
        const cell = cellAt(r, c);
        if (cell) ids.add(cell.id);
      }
    }
    return ids;
  };

  // ---------------------------------------------------------------- selection

  const onCellDown = (e, r, c) => {
    e.preventDefault();
    const id = cellAt(r, c).id;
    if (e.shiftKey && anchor) {
      setSel(rect(anchor, { r, c }));
      return;
    }
    dragging.current = true;
    setAnchor({ r, c });
    if (e.metaKey || e.ctrlKey) {
      setSel((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
    } else {
      setSel(new Set([id]));
    }
  };
  const onCellEnter = (r, c) => {
    if (dragging.current && anchor) setSel(rect(anchor, { r, c }));
  };
  useEffect(() => {
    const up = () => { dragging.current = false; };
    window.addEventListener('mouseup', up);
    return () => window.removeEventListener('mouseup', up);
  }, []);

  const selectRow = (r) => setSel(new Set(floors[r].cells.map((c) => c.id)));
  const selectColumn = (c) => setSel(new Set(floors.map((f) => f.cells[c]?.id).filter(Boolean)));
  const selectAll = () => setSel(new Set(floors.flatMap((f) => f.cells.map((c) => c.id))));

  useEffect(() => {
    const onKey = (e) => {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); }
      else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'a') { e.preventDefault(); selectAll(); }
      else if (e.key === 'Escape') setSel(new Set());
      else if ((e.key === 'Delete' || e.key === 'Backspace') && sel.size) removeCells(sel);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // ---------------------------------------------------------------- floor actions

  const addFlat = (r) => commit(floors.map((f, i) => (i === r && f.cells.length < MAX_PER_FLOOR
    ? { ...f, cells: [...f.cells, newCell(f.cells.at(-1)?.type || setup.type)] } : f)));
  const removeFloor = (r) => commit(floors.filter((_, i) => i !== r));
  const addFloorOnTop = () => {
    if (floors.length >= MAX_FLOORS) return;
    const top = floors[0];
    const floor = top ? Math.max(1, top.floor + 1) : Math.max(1, Number(setup.from) || 1);
    commit([{ floor, cells: (top?.cells || Array.from({ length: setup.perFloor }, () => ({ type: setup.type, area: '' })))
      .map((c) => newCell(c.type, { area: c.area, status: c.status || 'ready' })) }, ...floors]);
  };
  /** Copy a floor's layout (types, sizes, status) to every floor above it. */
  const copyUp = (r) => {
    const src = floors[r];
    commit(floors.map((f, i) => (i < r && f.floor !== 0
      ? { ...f, cells: src.cells.map((c) => newCell(c.type, { area: c.area, status: c.status })) } : f)));
    notify(`Copied floor ${src.floor === 0 ? 'G' : src.floor} to ${r} floor${r === 1 ? '' : 's'} above`);
  };

  // ---------------------------------------------------------------- selection actions

  const selected = floors.flatMap((f) => f.cells.filter((c) => sel.has(c.id)));
  const oneSelected = selected.length === 1 ? selected[0] : null;
  useEffect(() => { setRename(oneSelected ? numbers[oneSelected.id] || '' : ''); }, [oneSelected?.id]); // eslint-disable-line

  const setType = (type) => mapSelected((c) => ({ ...c, type }));
  const setStatus = (status) => mapSelected((c) => ({ ...c, status }));
  /** Remove flats from the layout (empty floors disappear). */
  const removeCells = (ids) => {
    commit(floors.map((f) => ({ ...f, cells: f.cells.filter((c) => !ids.has(c.id)) })).filter((f) => f.cells.length));
    setSel(new Set());
  };
  const applyArea = () => {
    const v = String(area).trim();
    if (v && !(Number(v) > 0)) return;
    mapSelected((c) => ({ ...c, area: v }));
  };
  const applyRename = () => {
    const v = rename.trim();
    if (!oneSelected) return;
    const clash = Object.entries(numbers).some(([id, n]) => id !== oneSelected.id && n === v);
    if (clash) { notify(`${v} is already used in this layout`, true); return; }
    mapSelected((c) => ({ ...c, name: v }));
  };

  // ---------------------------------------------------------------- totals and create

  const flats = floors.flatMap((f) => f.cells.map((c) => ({ c, floor: f.floor, number: numbers[c.id] })));
  const toCreate = flats.filter((x) => !existingNumbers.has(x.number));
  const clashes = flats.length - toCreate.length;
  const counts = FLAT_TYPES.map((t) => [t, toCreate.filter((x) => x.c.type === t.id).length]).filter(([, n]) => n);
  const maxCells = floors.reduce((m, f) => Math.max(m, f.cells.length), 0);
  const widestFloor = Math.max(maxCells, ...existingFloors.map((f) => f.units.length), 1);
  // Room left for flats: tower padding (32), floor number column + gap (56), floor buttons (~96).
  const fitCell = Math.floor((canvasWidth - 184) / widestFloor) - 8;
  const cellSize = zoom === 'fit' ? Math.max(MIN_CELL, Math.min(MAX_FIT_CELL, fitCell)) : zoom;
  const density = cellSize >= 78 ? 'full' : cellSize >= 58 ? 'compact' : 'mini';
  const zoomBy = (dir) => setZoom(() => {
    const next = dir > 0 ? ZOOM_STEPS.find((z) => z > cellSize) : [...ZOOM_STEPS].reverse().find((z) => z < cellSize);
    return next ?? cellSize;
  });
  const prefix = setup.style === 'code' ? `${tCode}-` : setup.style === 'codeplain' ? tCode : '';
  /** Small boxes show the number without the tower code (RR1-1001 -> 1001); the tooltip has the full number. */
  const shortNo = (n) => (density === 'mini' && prefix && n?.startsWith(prefix) ? n.slice(prefix.length) : n);

  const create = async () => {
    setError(null);
    if (isNew && !name.trim()) { setError('Give the tower a name (top left).'); return; }
    if (!toCreate.length) return;
    setSaving(true);
    try {
      let tower = givenTower;
      const top = toCreate.reduce((m, x) => Math.max(m, x.floor), 0);
      if (isNew) {
        tower = await api.post('/manage/towers/', { community: community.id, name: name.trim(), code: code.trim(), floors: top });
      }
      const units = toCreate.map(({ c, floor, number }) => ({
        number, floor, unit_type: TYPE[c.type].unit_type, bedrooms: TYPE[c.type].bedrooms, status: c.status || 'ready',
        ...(c.area ? { area_sqft: Number(c.area) } : {}),
      }));
      const res = await api.post(`/manage/towers/${tower.id}/bulk-units/`, { units });
      notify(`${tower.name}: ${res.created} flats created${res.skipped ? `, ${res.skipped} already existed` : ''}`);
      onDone?.(tower);
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  };

  const close = async () => {
    if (dirty && !(await confirmDialog({
      title: 'Discard this design?', message: 'Nothing has been created yet. Your layout will be lost.', tone: 'warning',
      confirmLabel: 'Discard', cancelLabel: 'Keep designing',
    }))) return;
    onClose();
  };

  // ---------------------------------------------------------------- render

  const statusCounts = FLAT_STATUS.map((x) => [x, toCreate.filter((f) => (f.c.status || 'ready') === x.id).length]).filter(([, n]) => n);
  const selStatus = selected.length && selected.every((c) => c.status === selected[0].status) ? selected[0].status : null;
  const selType = selected.length && selected.every((c) => c.type === selected[0].type) ? selected[0].type : null;

  const floorsToCreate = new Set(toCreate.map((x) => x.floor)).size;
  const createButton = (
    <button type="button" className="btn primary" disabled={saving || !toCreate.length} onClick={create}>
      {saving ? <><BtnSpinner /> Creating…</> : <><Check size={16} /> {isNew ? `Create tower & ${toCreate.length} flats` : `Create ${toCreate.length} flats`}</>}
    </button>
  );

  return (
    <div className="designer" role="dialog" aria-label="Building designer">
      <header className="designer-head">
        <span className="designer-logo"><Building2 size={18} /></span>
        <div className="designer-title">
          <h2>{isNew ? 'Design a new building' : givenTower.name}</h2>
          <div className="muted small">Nothing is saved until you press Create.</div>
        </div>
        <div className="designer-actions">
          <div className="designer-total">
            <b>{toCreate.length}</b> new flat{toCreate.length === 1 ? '' : 's'} · <b>{floorsToCreate}</b> floor{floorsToCreate === 1 ? '' : 's'}
            {clashes > 0 && <span className="muted"> · {clashes} already exist</span>}
          </div>
          <button type="button" className="btn ghost" onClick={undo} disabled={!history.length} title="Undo (Ctrl/⌘ Z)"><Undo2 size={15} /> Undo</button>
          <button type="button" className="btn" onClick={close}>Cancel</button>
          {createButton}
        </div>
      </header>

      <div className="designer-body">
        <aside className="designer-side">
          <section className="side-card">
            <h4>Building</h4>
            <select value={towerId} onChange={(e) => setTowerId(e.target.value)}>
              <option value="new">+ New tower</option>
              {towers.map((t) => <option key={t.id} value={t.id}>{t.name}{t.units_count ? ` · ${t.units_count} flats` : ''}</option>)}
            </select>
            {isNew && (
              <div className="grid" style={{ gridTemplateColumns: '1fr 86px', gap: 8, marginTop: 10 }}>
                <label className="field"><span>Name *</span>
                  <input type="text" placeholder="e.g. Al Noor" value={name} onChange={(e) => setName(e.target.value)} autoFocus /></label>
                <label className="field"><span>Code</span>
                  <input type="text" maxLength={6} placeholder={towerCode({ name: name || 'Tower A' })} value={code}
                    onChange={(e) => setCode(e.target.value.toUpperCase())} /></label>
              </div>
            )}
          </section>

          <section className="side-card">
            <h4>Layout</h4>
            <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <label className="field"><span>From floor</span>
                <input type="number" min="1" value={setup.from} onChange={(e) => applySetup({ from: e.target.value })} /></label>
              <label className="field"><span>To floor</span>
                <input type="number" min="1" value={setup.to} onChange={(e) => applySetup({ to: e.target.value })} /></label>
            </div>
            <div className="field stepper-field"><span>Flats per floor</span>
              <div className="stepper">
                <button type="button" onClick={() => applySetup({ perFloor: Math.max(1, setup.perFloor - 1) })} aria-label="Fewer"><Minus size={14} /></button>
                <b>{setup.perFloor}</b>
                <button type="button" onClick={() => applySetup({ perFloor: Math.min(MAX_PER_FLOOR, setup.perFloor + 1) })} aria-label="More"><Plus size={14} /></button>
              </div>
            </div>
            <label className="field"><span>Ground floor</span>
              <select value={setup.ground} onChange={(e) => applySetup({ ground: e.target.value })}>
                <option value="none">Lobby / parking (no flats)</option>
                <option value="shops">Shops</option>
                <option value="flats">Flats</option>
              </select></label>
            <label className="field"><span>Most flats are</span>
              <select value={setup.type} onChange={(e) => applySetup({ type: e.target.value })}>
                {FLAT_TYPES.filter((t) => t.unit_type === 'apartment').map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
              </select></label>
            <label className="field" style={{ marginBottom: 0 }}><span>Numbering</span>
              <select value={setup.style} onChange={(e) => setSetup((x) => ({ ...x, style: e.target.value }))}>
                {NUMBERING.map((n) => <option key={n.id} value={n.id}>{n.id.startsWith('code') ? n.label.replaceAll('A', tCode) : n.label}</option>)}
              </select></label>
            {dirty && <button type="button" className="btn ghost sm" style={{ marginTop: 10 }} onClick={() => applySetup({})}><RotateCcw size={14} /> Start over from these settings</button>}
          </section>

          {existing?.length > 0 && (
            <section className="side-card">
              <h4>Already built</h4>
              <div className="mix">
                <div className="mix-row"><Building2 size={13} />Flats<b>{existing.length}</b></div>
                {existingCounts.map(([k, n]) => (
                  <div key={k} className="mix-row"><i style={{ background: OCCUPANCY[k].color, borderRadius: '50%' }} />{OCCUPANCY[k].label}<b>{n}</b></div>
                ))}
                {FLAT_STATUS.filter((x) => x.id !== 'ready').map((x) => {
                  const n = existing.filter((u) => u.status === x.id).length;
                  return n ? <div key={x.id} className="mix-row"><x.icon size={13} />{x.label}<b>{n}</b></div> : null;
                })}
              </div>
            </section>
          )}

          <section className="side-card">
            <h4>{existing?.length ? 'New flats' : 'This building'}</h4>
            <div className="mix">
              {counts.length ? counts.map(([t, n]) => (
                <div key={t.id} className="mix-row"><i style={{ background: t.color }} />{t.label}<b>{n}</b></div>
              )) : <div className="muted small">No flats yet</div>}
              {statusCounts.filter(([x]) => x.id !== 'ready').map(([x, n]) => (
                <div key={x.id} className="mix-row"><x.icon size={13} />{x.label}<b>{n}</b></div>
              ))}
            </div>
          </section>

          <section className="designer-tips muted small">
            <p><CopyPlus size={13} /><span>Design one floor, then hover it and press the copy icon on its right to repeat it on every floor above.</span></p>
            <p><Trash2 size={13} /><span>Hover a flat and press × to remove it, or select flats and press Delete.</span></p>
          </section>
        </aside>

        <main className={`designer-canvas d-${density}`} ref={canvasRef} style={{ '--cell': `${cellSize}px` }}>
          {error && <div className="error-box">{error}</div>}
          <div className="canvas-toolbar">
            <div className="legend-row">
                {FLAT_TYPES.map((t) => <span key={t.id} className="legend-item"><i style={{ background: t.color }} />{t.label}</span>)}
                <span className="legend-item"><i className="li-uc" />Under construction</span>
                {existing.length > 0 && Object.entries(OCCUPANCY).map(([k, o]) => (
                  <span key={k} className="legend-item"><i style={{ background: o.color, borderRadius: '50%' }} />{o.label}</span>
                ))}
              </div>
            <div className="zoom-ctl" role="group" aria-label="Zoom">
              <button type="button" onClick={() => zoomBy(-1)} disabled={cellSize <= ZOOM_STEPS[0]} title="Smaller flats"><ZoomOut size={15} /></button>
              <button type="button" className={zoom === 'fit' ? 'active' : ''} onClick={() => setZoom('fit')} title="Fit the widest floor on screen">
                <Maximize2 size={13} /> Fit
              </button>
              <button type="button" onClick={() => zoomBy(1)} disabled={cellSize >= ZOOM_STEPS.at(-1)} title="Bigger flats"><ZoomIn size={15} /></button>
            </div>
          </div>
          {existing === null ? <div className="muted">Loading the tower…</div> : (
            <div className="canvas-inner">
              {existing.length > 0 && (
                <div className="info-box">
                  {givenTower.name} already has {plural(existing.length, 'flat')} ({existingCounts[0][1]} occupied). They are shown below the new
                  floors and are not changed here. New flats with a number that already exists are shown faded and skipped.
                </div>
              )}

              <div className="tower-view">
                <div className="tower-roof">
                  <span className="roof-name"><Layers size={15} /> {isNew ? (name || 'New tower') : givenTower.name}</span>
                  <span className="muted small">{plural(floors.length, existing.length ? 'new floor' : 'floor')} · {plural(flats.length, existing.length ? 'new flat' : 'flat')}{existing.length ? ` · ${plural(existing.length, 'existing flat')}` : ''}</span>
                  <button type="button" className="btn sm roof-btn" onClick={addFloorOnTop}><ArrowUpToLine size={13} /> Add floor</button>
                </div>
                <div className="tower-cols" style={{ gridTemplateColumns: `48px repeat(${maxCells}, var(--cell))` }}>
                  <span className="floor-tag-wrap" />
                  {Array.from({ length: maxCells }, (_, c) => (
                    <div key={c} className="col-head" title="Select this stack on every floor">
                      <button type="button" className="col-select" onClick={() => selectColumn(c)}>{colName(c)}</button>
                    </div>
                  ))}
                </div>
                {floors.map((f, r) => (
                  <div className="tower-floor" key={`${f.floor}-${r}`}>
                    <div className="floor-cells" style={{ gridTemplateColumns: `48px repeat(${maxCells}, var(--cell))` }}>
                      <div className="floor-tag-wrap"><button type="button" className="floor-tag" title="Select this floor" onClick={() => selectRow(r)}>{f.floor === 0 ? 'G' : f.floor}</button></div>
                      {Array.from({ length: maxCells }, (_, c) => {
                        const cell = f.cells[c];
                        if (!cell) return <span key={c} />;
                        const t = TYPE[cell.type];
                        const number = numbers[cell.id];
                        const exists = existingNumbers.has(number);
                        const st = STATUS[cell.status] || STATUS.ready;
                        return (
                          <div key={cell.id}
                            className={`seat${exists ? ' exists' : ''}${sel.has(cell.id) ? ' on' : ''} st-${cell.status || 'ready'}`}
                            style={{ '--seat': t.color }} role="button" tabIndex={-1}
                            title={`${number} · ${t.label}${cell.area ? ` · ${cell.area} sq ft` : ''} · ${st.label}${exists ? ' · already exists' : ''}`}
                            onMouseDown={(e) => onCellDown(e, r, c)} onMouseEnter={() => onCellEnter(r, c)}>
                            <span className="seat-no">{shortNo(number)}</span>
                            <span className="seat-meta"><i />{t.short}{cell.area && density === 'full' ? ` · ${cell.area}` : ''}</span>
                            {cell.status !== 'ready' && cell.status && <span className="seat-flag"><st.icon size={11} /></span>}
                            <button type="button" className="seat-x" title="Remove this flat"
                              onMouseDown={(e) => { e.stopPropagation(); e.preventDefault(); removeCells(new Set([cell.id])); }}>
                              <X size={11} />
                            </button>
                          </div>
                        );
                      })}
                    </div>
                    <div className="floor-actions">
                      <button type="button" className="icon-btn sm" title="Add a flat on this floor" onClick={() => addFlat(r)}><Plus size={14} /></button>
                      {r > 0 && f.floor !== 0 && (
                        <button type="button" className="icon-btn sm" title="Copy this floor to every floor above" onClick={() => copyUp(r)}><CopyPlus size={14} /></button>
                      )}
                      <button type="button" className="icon-btn sm danger" title="Remove this floor" onClick={() => removeFloor(r)}><Trash2 size={14} /></button>
                    </div>
                  </div>
                ))}
                {existingFloors.length > 0 && (
                  <>
                    <div className="tower-divider"><Lock size={12} /> Already built · read only</div>
                    {existingFloors.map(({ floor, units }) => (
                      <div className="tower-floor existing" key={`x${floor}`}>
                        <div className="floor-cells" style={{ gridTemplateColumns: `48px repeat(${Math.max(maxCells, units.length)}, var(--cell))` }}>
                          <div className="floor-tag-wrap"><span className="floor-tag static">{floor === 0 ? 'G' : floor}</span></div>
                          {units.map((u) => {
                            const t = typeOfUnit(u);
                            const occ = occOf(u);
                            const st = STATUS[u.status] || STATUS.ready;
                            const names = occupancy[u.id]?.names || [];
                            return (
                              <div key={u.id} className={`seat locked occ-${occ} st-${u.status || 'ready'}`} style={{ '--seat': t.color, '--occ': OCCUPANCY[occ].color }}
                                title={[`${u.number} · ${t.label}${u.area_sqft ? ` · ${u.area_sqft} sq ft` : ''}`, st.label, OCCUPANCY[occ].label, ...names].join('\n')}>
                                <span className="seat-no">{shortNo(u.number)}</span>
                                <span className="seat-meta"><i />{t.short} · {OCCUPANCY[occ].short || OCCUPANCY[occ].label}</span>
                                {u.status && u.status !== 'ready' && <span className="seat-flag"><st.icon size={11} /></span>}
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ))}
                  </>
                )}
                <div className="tower-base" />
              </div>
            </div>
          )}
        </main>
      </div>

      <footer className="designer-foot">
        {sel.size > 0 ? (
          <div className="dock">
            <div className="dock-group">
              <span className="dock-count">{sel.size}</span>
              <span className="dock-label">selected</span>
            </div>
            <div className="dock-group">
              <span className="dock-label">Type</span>
              <div className="type-row">
                {FLAT_TYPES.map((t) => (
                  <button key={t.id} type="button" className={`type-chip${selType === t.id ? ' active' : ''}`} style={{ '--seat': t.color }}
                    onClick={() => setType(t.id)} title={t.label}><i />{t.short}</button>
                ))}
              </div>
            </div>
            <div className="dock-group">
              <span className="dock-label">Status</span>
              <div className="seg">
                {FLAT_STATUS.map((x) => (
                  <button key={x.id} type="button" className={selStatus === x.id ? 'active' : ''} onClick={() => setStatus(x.id)} title={x.label}>
                    <x.icon size={13} /> {x.id === 'under_construction' ? 'Building' : x.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="dock-group">
              <div className="inline-field" title="Flat size in square feet">
                <Ruler size={14} />
                <span className="small">Size</span>
                <input type="number" min="1" placeholder="sq ft" value={area} onChange={(e) => setArea(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && applyArea()} />
                <button type="button" onClick={applyArea}>Apply</button>
              </div>
              {oneSelected && (
                <div className="inline-field">
                  <span className="small">Flat no.</span>
                  <input type="text" value={rename} onChange={(e) => setRename(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && applyRename()} />
                  <button type="button" onClick={applyRename}>Rename</button>
                </div>
              )}
            </div>
            <div className="dock-group end">
              <button type="button" className="btn sm danger" onClick={() => removeCells(sel)}><Trash2 size={14} /> Delete</button>
              <button type="button" className="icon-btn" onClick={() => setSel(new Set())} title="Clear selection (Esc)"><X size={16} /></button>
            </div>
          </div>
        ) : (
          <div className="dock hint">
            <MousePointerSquareDashed size={16} />
            <span>Click a flat to change its type, size or status. Drag to select many, click a floor number for the whole floor or a letter for the whole stack.</span>
          </div>
        )}
      </footer>
    </div>
  );
}
