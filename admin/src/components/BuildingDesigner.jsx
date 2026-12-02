import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUpDown, ArrowUpToLine, BetweenVerticalStart, Building2, Check, ChevronLeft, ChevronRight, CircleCheck, CopyPlus,
  Footprints, GripVertical, HardHat, Layers,
  Lock, Minus, MousePointerSquareDashed, Plus, RotateCcw, Ruler, SquareDashed, Trash2, Undo2, Wind, X,
} from 'lucide-react';
import { api } from '../api.js';
import { BtnSpinner, useSession } from '../session.jsx';
import { NUMBERING, towerCode } from './QuickAddFlats.jsx';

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
const newCell = (type, extra = {}) => ({ id: `c${++seq}`, type, area: '', gap: false, name: '', status: 'ready', ...extra });

/** Building core: positions that are not flats. They keep their place in the layout and are skipped in numbering. */
export const CORE = [
  { id: 'lift', label: 'Lift', icon: ArrowUpDown, hint: 'Lift shaft: joins up through the floors' },
  { id: 'stairs', label: 'Stairs', icon: Footprints, hint: 'Staircase / fire exit' },
  { id: 'duct', label: 'Duct', icon: Wind, hint: 'Service shaft, electrical or garbage room' },
  { id: 'void', label: 'Empty', icon: SquareDashed, hint: 'Corridor, open space or no flat here' },
];
const CORE_BY = Object.fromEntries(CORE.map((x) => [x.id, x]));
const coreOf = (c) => (c.gap ? CORE_BY[c.kind] || CORE_BY.lift : null);

/** Flat status: only ready flats can be joined by residents. */
export const FLAT_STATUS = [
  { id: 'ready', label: 'Ready', icon: CircleCheck },
  { id: 'under_construction', label: 'Under construction', icon: HardHat },
  { id: 'unavailable', label: 'Not available', icon: Lock },
];
const STATUS = Object.fromEntries(FLAT_STATUS.map((x) => [x.id, x]));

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

/** Flat numbers from position: gaps (lift, stairs) are skipped; renamed cells keep their own name. */
function numberAll(floors, style, code) {
  const make = (NUMBERING.find((n) => n.id === style) || NUMBERING[0]).make;
  const prefix = style === 'code' ? `${code}-` : style === 'codeplain' ? code : '';
  const out = {};
  for (const f of floors) {
    let i = 0;
    for (const c of f.cells) {
      if (c.gap) continue;
      i += 1;
      out[c.id] = c.name || (f.floor === 0 ? `${prefix}G${String(i).padStart(2, '0')}` : make(f.floor, i, code));
    }
  }
  return out;
}

/**
 * Full-screen building designer, like picking seats: build the floors, select flats (click, drag, shift-click,
 * whole floor or whole stack), set their type and size, mark lifts / stairs, then create everything at once.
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
  const [area, setArea] = useState('');
  const [rename, setRename] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const tCode = isNew ? (code.trim() || towerCode({ name: name || 'T' })) : towerCode(givenTower);

  useEffect(() => {
    if (isNew) { setExisting([]); return; }
    setExisting(null);
    api.listAll('/manage/units/', { tower: givenTower.id }).then(setExisting).catch((e) => setError(e.message));
  }, [isNew, givenTower?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Start above the existing flats when adding to a tower that already has some.
  useEffect(() => {
    if (!existing?.length || preset) return;
    const top = existing.reduce((m, u) => Math.max(m, u.floor ?? 0), 0);
    applySetup({ from: top + 1, to: Math.max(top + 1, givenTower?.floors || top + 1) }, true);
  }, [existing]); // eslint-disable-line react-hooks/exhaustive-deps

  const existingNumbers = useMemo(() => new Set((existing || []).map((u) => u.number)), [existing]);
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

  function applySetup(patch, force = false) {
    const next = { ...setup, ...patch };
    setSetup(next);
    if (force || !dirty || window.confirm('Rebuild the layout? Your edits to individual flats will be lost.')) {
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
    commit([{ floor, cells: (top?.cells || Array.from({ length: setup.perFloor }, () => ({ type: setup.type, gap: false, area: '' })))
      .map((c) => newCell(c.type, { gap: c.gap, kind: c.kind, area: c.area, status: c.status || 'ready' })) }, ...floors]);
  };
  /** Copy a floor's layout (types, sizes, lifts / stairs) to every floor above it. */
  const copyUp = (r) => {
    const src = floors[r];
    commit(floors.map((f, i) => (i < r && f.floor !== 0
      ? { ...f, cells: src.cells.map((c) => newCell(c.type, { gap: c.gap, kind: c.kind, area: c.area, status: c.status })) } : f)));
    notify(`Copied floor ${src.floor === 0 ? 'G' : src.floor} to ${r} floor${r === 1 ? '' : 's'} above`);
  };

  // ---------------------------------------------------------------- selection actions

  const selected = floors.flatMap((f) => f.cells.filter((c) => sel.has(c.id)));
  const oneSelected = selected.length === 1 ? selected[0] : null;
  useEffect(() => { setRename(oneSelected ? numbers[oneSelected.id] || '' : ''); }, [oneSelected?.id]); // eslint-disable-line

  const setType = (type) => mapSelected((c) => ({ ...c, type, gap: false }));
  const setCore = (kind) => mapSelected((c) => ({ ...c, gap: !!kind, kind: kind || null }));
  /** Insert a lift / stair core at a position on every floor (e.g. a lift between flats B and C). */
  const [corePos, setCorePos] = useState(1);
  const insertCore = (kind) => {
    const at = Math.max(0, Math.min(Number(corePos), maxCells));
    commit(floors.map((f) => {
      const cells = [...f.cells];
      cells.splice(Math.min(at, cells.length), 0, newCell(setup.type, { gap: true, kind }));
      return { ...f, cells: cells.slice(0, MAX_PER_FLOOR) };
    }));
    notify(`${CORE_BY[kind].label} added on every floor`);
  };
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

  const flats = floors.flatMap((f) => f.cells.filter((c) => !c.gap).map((c) => ({ c, floor: f.floor, number: numbers[c.id] })));
  const toCreate = flats.filter((x) => !existingNumbers.has(x.number));
  const clashes = flats.length - toCreate.length;
  const counts = FLAT_TYPES.map((t) => [t, toCreate.filter((x) => x.c.type === t.id).length]).filter(([, n]) => n);
  const maxCells = floors.reduce((m, f) => Math.max(m, f.cells.length), 0);
  /** Lifts / staircases = columns that hold that core on at least one floor. */
  const coreColumns = (kind) => new Set(floors.flatMap((f) => f.cells.map((c, i) => (c.gap && (c.kind || 'lift') === kind ? i : -1)))
    .filter((i) => i >= 0)).size;
  const lifts = coreColumns('lift');
  const stairs = coreColumns('stairs');

  /** What each column is when every floor has the same core there (a lift shaft, a staircase…); null for flats. */
  const columnCore = Array.from({ length: maxCells }, (_, c) => {
    const cells = floors.map((f) => f.cells[c]).filter(Boolean);
    if (!cells.length || !cells.every((x) => x.gap)) return null;
    const k = cells[0].kind || 'lift';
    return cells.every((x) => (x.kind || 'lift') === k) ? k : null;
  });
  const coreCols = columnCore.map((k, i) => (k ? { k, i } : null)).filter(Boolean);
  /** Move a whole column (all floors) to another position, e.g. drag the lift shaft between other flats. */
  const moveColumn = (from, to) => {
    if (from === to || from == null) return;
    commit(floors.map((f) => {
      if (from >= f.cells.length) return f;
      const cells = [...f.cells];
      const [x] = cells.splice(from, 1);
      cells.splice(Math.min(to, cells.length), 0, x);
      return { ...f, cells };
    }));
  };
  const removeColumn = (c) => commit(floors.map((f) => ({ ...f, cells: f.cells.filter((_, i) => i !== c) })).filter((f) => f.cells.length));
  const removeAllCores = () => commit(floors.map((f) => ({ ...f, cells: f.cells.filter((x) => !x.gap) })).filter((f) => f.cells.length));
  const [dragCol, setDragCol] = useState(null);
  const [dropCol, setDropCol] = useState(null);

  const create = async () => {
    setError(null);
    if (isNew && !name.trim()) { setError('Give the tower a name (top left).'); return; }
    if (!toCreate.length) return;
    setSaving(true);
    try {
      let tower = givenTower;
      const top = toCreate.reduce((m, x) => Math.max(m, x.floor), 0);
      if (isNew) {
        tower = await api.post('/manage/towers/', { community: community.id, name: name.trim(), code: code.trim(), floors: top,
          ...(lifts ? { lifts } : {}) });
      }
      const units = toCreate.map(({ c, floor, number }) => ({
        number, floor, unit_type: TYPE[c.type].unit_type, bedrooms: TYPE[c.type].bedrooms, status: c.status || 'ready',
        ...(c.area ? { area_sqft: Number(c.area) } : {}),
      }));
      const res = await api.post(`/manage/towers/${tower.id}/bulk-units/`, { units });
      // Save the floor plan (where lifts, stairs and ducts are) so the building plan shows it later.
      const designed = floors.map((f) => ({ floor: f.floor, cells: f.cells.map((c) => (c.gap ? { k: c.kind || 'lift' } : { n: numbers[c.id] })) }));
      const kept = (tower.layout?.floors || []).filter((f) => !designed.some((d) => d.floor === f.floor));
      await api.patch(`/manage/towers/${tower.id}/`, { layout: { floors: [...kept, ...designed] }, ...(lifts ? { lifts } : {}) });
      notify(`${tower.name}: ${res.created} flats created${res.skipped ? `, ${res.skipped} already existed` : ''}`);
      onDone?.(tower);
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  };

  const close = () => {
    if (dirty && !window.confirm('Close the designer? Nothing has been created yet.')) return;
    onClose();
  };

  // ---------------------------------------------------------------- render

  const statusCounts = FLAT_STATUS.map((x) => [x, toCreate.filter((f) => (f.c.status || 'ready') === x.id).length]).filter(([, n]) => n);
  const selStatus = selected.length && selected.every((c) => c.status === selected[0].status) ? selected[0].status : null;
  const selType = selected.length && selected.every((c) => c.type === selected[0].type) ? selected[0].type : null;

  return (
    <div className="designer" role="dialog" aria-label="Building designer">
      <header className="designer-head">
        <span className="designer-logo"><Building2 size={18} /></span>
        <div className="grow">
          <h2>{isNew ? 'Design a new building' : givenTower.name}</h2>
          <div className="muted small">Select flats like seats: click, drag or shift-click. Nothing is saved until you create.</div>
        </div>
        <button className="btn ghost sm" onClick={undo} disabled={!history.length} title="Undo (Ctrl/⌘ Z)"><Undo2 size={15} /> Undo</button>
        <button className="icon-btn" onClick={close} aria-label="Close"><X size={18} /></button>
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

          <section className="side-card">
            <h4>Lifts &amp; stairs</h4>
            <p className="muted small" style={{ margin: '0 0 10px' }}>Add a core on every floor, between flats. Numbers skip it.</p>
            <div className="core-insert">
              <label className="small muted">Before column</label>
              <select value={corePos} onChange={(e) => setCorePos(e.target.value)}>
                {Array.from({ length: maxCells + 1 }, (_, i) => (
                  <option key={i} value={i}>{i === maxCells ? 'At the end' : `${String.fromCharCode(65 + (i % 26))}${i === 0 ? ' (start)' : ''}`}</option>
                ))}
              </select>
            </div>
            <div className="core-buttons">
              {CORE.slice(0, 3).map((x) => (
                <button key={x.id} type="button" className={`core-btn k-${x.id}`} onClick={() => insertCore(x.id)} title={x.hint}>
                  <x.icon size={15} /> {x.label}
                </button>
              ))}
            </div>
            {coreCols.length > 0 && (
              <div className="core-list">
                {coreCols.map(({ k, i }) => {
                  const Icon = CORE_BY[k].icon;
                  return (
                    <div key={i} className={`core-row k-${k}`}>
                      <span className="core-chip"><Icon size={13} /></span>
                      <span className="grow">{CORE_BY[k].label} <span className="muted">· column {String.fromCharCode(65 + (i % 26))}</span></span>
                      <button type="button" className="icon-btn sm" disabled={i === 0} onClick={() => moveColumn(i, i - 1)} title="Move left"><ChevronLeft size={14} /></button>
                      <button type="button" className="icon-btn sm" disabled={i === maxCells - 1} onClick={() => moveColumn(i, i + 1)} title="Move right"><ChevronRight size={14} /></button>
                      <button type="button" className="icon-btn sm danger" onClick={() => removeColumn(i)} title="Remove from every floor"><Trash2 size={13} /></button>
                    </div>
                  );
                })}
                <button type="button" className="btn ghost sm" style={{ marginTop: 4 }} onClick={removeAllCores}><Trash2 size={13} /> Remove all lifts, stairs &amp; ducts</button>
              </div>
            )}
          </section>

          <section className="side-card">
            <h4>This building</h4>
            <div className="mix">
              {counts.length ? counts.map(([t, n]) => (
                <div key={t.id} className="mix-row"><i style={{ background: t.color }} />{t.label}<b>{n}</b></div>
              )) : <div className="muted small">No flats yet</div>}
              {statusCounts.filter(([x]) => x.id !== 'ready').map(([x, n]) => (
                <div key={x.id} className="mix-row"><x.icon size={13} />{x.label}<b>{n}</b></div>
              ))}
              {lifts > 0 && <div className="mix-row"><ArrowUpDown size={13} />Lifts<b>{lifts}</b></div>}
              {stairs > 0 && <div className="mix-row"><Footprints size={13} />Staircases<b>{stairs}</b></div>}
            </div>
          </section>

          <section className="designer-tips muted small">
            <p><MousePointerSquareDashed size={13} /> Drag to select a block. Click a floor number for the floor, a letter for the whole stack.</p>
            <p><CopyPlus size={13} /> Design one floor, then <b>Copy up</b> to repeat it above.</p>
            <p><BetweenVerticalStart size={13} /> Add a lift or stairs core on every floor from <b>Lifts &amp; stairs</b>, or select cells and mark them.</p>
            <p><Trash2 size={13} /> Hover a flat and press × to remove it, or press Delete.</p>
          </section>
        </aside>

        <main className="designer-canvas">
          {error && <div className="error-box">{error}</div>}
          {existing === null ? <div className="muted">Loading the tower…</div> : (
            <div className="canvas-inner">
              {existing.length > 0 && (
                <div className="info-box">{givenTower.name} already has {existing.length} flats. Matching numbers are shown faded and skipped.</div>
              )}
              <div className="legend-row">
                {FLAT_TYPES.map((t) => <span key={t.id} className="legend-item"><i style={{ background: t.color }} />{t.label}</span>)}
                {CORE.map((x) => <span key={x.id} className="legend-item"><i className={`li-core k-${x.id}`} />{x.label}</span>)}
                <span className="legend-item"><i className="li-uc" />Under construction</span>
              </div>

              <div className="tower-view">
                <div className="tower-roof">
                  <span className="roof-name"><Layers size={15} /> {isNew ? (name || 'New tower') : givenTower.name}</span>
                  <span className="muted small">{floors.length} floors · {flats.length} flats</span>
                  <button type="button" className="btn sm roof-btn" onClick={addFloorOnTop}><ArrowUpToLine size={13} /> Add floor</button>
                </div>
                <div className="tower-cols" style={{ gridTemplateColumns: `48px repeat(${maxCells}, var(--cell))` }}>
                  <span />
                  {Array.from({ length: maxCells }, (_, c) => {
                    const k = columnCore[c];
                    const Icon = k ? CORE_BY[k].icon : null;
                    return (
                      <div key={c} className={`col-head${k ? ` is-core k-${k}` : ''}${dropCol === c && dragCol !== c ? ' drop' : ''}${dragCol === c ? ' dragging' : ''}`}
                        draggable onDragStart={(e) => { setDragCol(c); e.dataTransfer.effectAllowed = 'move'; }}
                        onDragOver={(e) => { e.preventDefault(); setDropCol(c); }} onDragLeave={() => setDropCol(null)}
                        onDrop={(e) => { e.preventDefault(); moveColumn(dragCol, c); setDragCol(null); setDropCol(null); }}
                        onDragEnd={() => { setDragCol(null); setDropCol(null); }}
                        title={k ? `${CORE_BY[k].label} on every floor: drag to move, × to remove` : 'Click to select this stack · drag to move the column'}>
                        <button type="button" className="col-select" onClick={() => selectColumn(c)}>
                          <GripVertical size={11} className="grip" />
                          {Icon ? <Icon size={12} /> : String.fromCharCode(65 + (c % 26))}
                        </button>
                        {k && <button type="button" className="col-x" onClick={() => removeColumn(c)} aria-label={`Remove ${CORE_BY[k].label}`}><X size={11} /></button>}
                      </div>
                    );
                  })}
                </div>
                {floors.map((f, r) => (
                  <div className="tower-floor" key={`${f.floor}-${r}`}>
                    <div className="floor-cells" style={{ gridTemplateColumns: `48px repeat(${maxCells}, var(--cell))` }}>
                      <button type="button" className="floor-tag" title="Select this floor" onClick={() => selectRow(r)}>{f.floor === 0 ? 'G' : f.floor}</button>
                      {Array.from({ length: maxCells }, (_, c) => {
                        const cell = f.cells[c];
                        if (!cell) return <span key={c} />;
                        const t = TYPE[cell.type];
                        const number = numbers[cell.id];
                        const exists = !cell.gap && existingNumbers.has(number);
                        const core = coreOf(cell);
                        // A lift / stairs / duct continues from the floor above: draw one joined shaft.
                        const above = r > 0 ? floors[r - 1].cells[c] : null;
                        const below = floors[r + 1]?.cells[c];
                        const joinUp = core && above?.gap && (above.kind || 'lift') === core.id && core.id !== 'void';
                        const joinDown = core && below?.gap && (below.kind || 'lift') === core.id && core.id !== 'void';
                        const st = STATUS[cell.status] || STATUS.ready;
                        return (
                          <div key={cell.id}
                            className={`seat${core ? ` core k-${core.id}` : ''}${joinUp ? ' join-up' : ''}${joinDown ? ' join-down' : ''}${exists ? ' exists' : ''}${sel.has(cell.id) ? ' on' : ''}${core ? '' : ` st-${cell.status || 'ready'}`}`}
                            style={{ '--seat': t.color }} role="button" tabIndex={-1}
                            title={core ? `${core.label} · ${core.hint}` : `${number} · ${t.label}${cell.area ? ` · ${cell.area} sq ft` : ''} · ${st.label}${exists ? ' · already exists' : ''}`}
                            onMouseDown={(e) => onCellDown(e, r, c)} onMouseEnter={() => onCellEnter(r, c)}>
                            {core ? (
                              <span className="core-label">{!joinUp && <><core.icon size={14} /><span>{core.label}</span></>}</span>
                            ) : (
                              <>
                                <span className="seat-no">{number}</span>
                                <span className="seat-meta"><i />{t.short}{cell.area ? ` · ${cell.area}` : ''}</span>
                                {cell.status !== 'ready' && cell.status && <span className="seat-flag"><st.icon size={11} /></span>}
                              </>
                            )}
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
              <div className="inline-field">
                <Ruler size={14} />
                <input type="number" min="1" placeholder="Sq ft" value={area} onChange={(e) => setArea(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && applyArea()} />
                <button type="button" onClick={applyArea}>Set</button>
              </div>
              {oneSelected && !oneSelected.gap && (
                <div className="inline-field">
                  <span className="small muted">No.</span>
                  <input type="text" value={rename} onChange={(e) => setRename(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && applyRename()} />
                  <button type="button" onClick={applyRename}>Rename</button>
                </div>
              )}
            </div>
            <div className="dock-group end">
              <div className="seg" title="Not a flat: kept in the layout, skipped in numbering">
                {CORE.map((x) => (
                  <button key={x.id} type="button" className={selected.length && selected.every((c) => c.gap && (c.kind || 'lift') === x.id) ? 'active' : ''}
                    onClick={() => setCore(x.id)} title={x.hint}><x.icon size={13} /> {x.label}</button>
                ))}
              </div>
              {selected.some((c) => c.gap) && <button type="button" className="btn sm" onClick={() => setCore(null)}><RotateCcw size={14} /> Make flats</button>}
              <button type="button" className="btn sm danger" onClick={() => removeCells(sel)}><Trash2 size={14} /> Delete</button>
              <button type="button" className="icon-btn" onClick={() => setSel(new Set())} title="Clear selection (Esc)"><X size={16} /></button>
            </div>
          </div>
        ) : (
          <div className="dock summary">
            <div className="grow">
              <div className="sum-main"><b>{toCreate.length}</b> flats on <b>{new Set(toCreate.map((x) => x.floor)).size}</b> floors</div>
              <div className="sum-mix">
                {counts.map(([t, n]) => <span key={t.id}><i style={{ background: t.color }} />{n} {t.short}</span>)}
                {lifts > 0 && <span><ArrowUpDown size={12} />{lifts} lift{lifts === 1 ? '' : 's'}</span>}
                {stairs > 0 && <span><Footprints size={12} />{stairs} staircase{stairs === 1 ? '' : 's'}</span>}
                {statusCounts.filter(([x]) => x.id !== 'ready').map(([x, n]) => <span key={x.id}><x.icon size={12} />{n} {x.label.toLowerCase()}</span>)}
                {clashes > 0 && <span className="muted">{clashes} already exist</span>}
              </div>
            </div>
            <button type="button" className="btn ghost" onClick={close}>Cancel</button>
            <button type="button" className="btn primary" disabled={saving || !toCreate.length} onClick={create}>
              {saving ? <><BtnSpinner /> Creating…</> : <><Check size={16} /> {isNew ? `Create tower & ${toCreate.length} flats` : `Create ${toCreate.length} flats`}</>}
            </button>
          </div>
        )}
      </footer>
    </div>
  );
}
