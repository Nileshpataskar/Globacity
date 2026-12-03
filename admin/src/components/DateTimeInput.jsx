import { CalendarDays, Clock, X } from 'lucide-react';

/**
 * Date + time picker for forms. Value is the local "YYYY-MM-DDTHH:MM" string (like datetime-local), or "".
 * A calendar date box, a time list in 15-minute steps ("4:15 PM"), quick picks and a plain-English read-back.
 */
const pad = (n) => String(n).padStart(2, '0');
const toValue = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
export const label12 = (hhmm) => {
  const [h, m] = hhmm.split(':').map(Number);
  return `${h % 12 || 12}:${pad(m)} ${h < 12 ? 'AM' : 'PM'}`;
};
export const TIMES = Array.from({ length: 96 }, (_, i) => `${pad(Math.floor(i / 4))}:${pad((i % 4) * 15)}`);
const DEFAULT_TIME = '18:00';

const QUICK = [
  ['Tomorrow', 1], ['In 3 days', 3], ['In 1 week', 7], ['In 2 weeks', 14],
];

function readBack(value) {
  const d = new Date(value);
  if (isNaN(d)) return '';
  const day = d.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  const time = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  const ms = d - Date.now();
  const days = Math.round(ms / 86400000);
  const hours = Math.round(ms / 3600000);
  const rel = ms < 0 ? 'in the past'
    : hours < 1 ? 'within the hour'
      : hours < 24 ? `in ${hours} hour${hours === 1 ? '' : 's'}`
        : `in ${days} day${days === 1 ? '' : 's'}`;
  return `${day} at ${time}, ${rel}`;
}

export default function DateTimeInput({ value, onChange, required }) {
  const [date, time] = value ? value.split('T') : ['', ''];
  const shownTime = time ? time.slice(0, 5) : '';
  const times = shownTime && !TIMES.includes(shownTime) ? [...TIMES, shownTime].sort() : TIMES;

  const setDate = (d) => onChange(d ? `${d}T${shownTime || DEFAULT_TIME}` : '');
  const setTime = (t) => {
    const today = toValue(new Date()).slice(0, 10);
    onChange(t ? `${date || today}T${t}` : '');
  };
  const quick = (days) => {
    const d = new Date();
    d.setDate(d.getDate() + days);
    const [h, m] = (shownTime || DEFAULT_TIME).split(':').map(Number);
    d.setHours(h, m, 0, 0);
    onChange(toValue(d));
  };
  const past = value && new Date(value) < new Date();

  return (
    <div className="dt-input">
      <div className="dt-row">
        <div className="dt-box">
          <CalendarDays size={15} />
          <input type="date" value={date} required={required} onChange={(e) => setDate(e.target.value)} aria-label="Date" />
        </div>
        <div className="dt-box">
          <Clock size={15} />
          <select value={shownTime} onChange={(e) => setTime(e.target.value)} aria-label="Time" required={required}>
            <option value="">Time…</option>
            {times.map((t) => <option key={t} value={t}>{label12(t)}</option>)}
          </select>
        </div>
        {!required && value && (
          <button type="button" className="icon-btn sm" onClick={() => onChange('')} title="Clear"><X size={14} /></button>
        )}
      </div>
      <div className="dt-quick">
        {QUICK.map(([label, days]) => (
          <button type="button" key={label} className="chip-btn" onClick={() => quick(days)}>{label}</button>
        ))}
      </div>
      {value && <div className={`dt-readback${past ? ' past' : ''}`}>{readBack(value)}</div>}
    </div>
  );
}
