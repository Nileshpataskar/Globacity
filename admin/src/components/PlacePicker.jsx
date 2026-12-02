import { useEffect, useRef, useState } from 'react';
import { MapPin } from 'lucide-react';
import { api } from '../api.js';

let countriesCache = null; // every country, loaded once per page

/**
 * Country + city for a community. Countries come from the server's bundled world list; the city box suggests cities
 * of that country as you type (biggest first) and also accepts any name that isn't listed.
 * value: { country: 'AE', city: 'Dubai' }
 */
export default function PlacePicker({ label, hint, value, onChange }) {
  const [countries, setCountries] = useState(countriesCache);
  const [error, setError] = useState(null);
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const box = useRef(null);

  useEffect(() => {
    if (countriesCache) return;
    api.get('/platform/geo/countries/')
      .then((list) => { countriesCache = list; setCountries(list); })
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!value.country) return setSuggestions([]);
    let alive = true;
    const t = setTimeout(() => {
      api.get('/platform/geo/cities/', { country: value.country, search: value.city.trim() })
        .then((list) => alive && (setSuggestions(list), setActive(-1)))
        .catch(() => alive && setSuggestions([]));
    }, 200);
    return () => { alive = false; clearTimeout(t); };
  }, [value.country, value.city]);

  const pick = (city) => {
    onChange({ ...value, city });
    setOpen(false);
  };
  const onKey = (e) => {
    if (!open || !suggestions.length) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((i) => Math.min(i + 1, suggestions.length - 1)); }
    if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
    if (e.key === 'Enter' && active >= 0) { e.preventDefault(); pick(suggestions[active].name); }
    if (e.key === 'Escape') setOpen(false);
  };

  const used = (countries || []).filter((c) => c.configured);
  const exact = suggestions.some((s) => s.name.toLowerCase() === value.city.trim().toLowerCase());

  return (
    <div className="place-picker">
      <label className="field">
        <span>{label}</span>
        {error ? <div className="error-box">{error}</div> : (
          <select value={value.country} disabled={!countries} aria-label="Country"
            onChange={(e) => onChange({ country: e.target.value, city: '' })}>
            <option value="">{countries ? '— Select country —' : 'Loading countries…'}</option>
            {used.length > 0 && (
              <optgroup label="Already used">
                {used.map((c) => <option key={`u${c.iso2}`} value={c.iso2}>{c.flag} {c.name}</option>)}
              </optgroup>
            )}
            <optgroup label="All countries">
              {(countries || []).map((c) => <option key={c.iso2} value={c.iso2}>{c.flag} {c.name} ({c.phone_code} · {c.currency})</option>)}
            </optgroup>
          </select>
        )}
      </label>
      <div className="field combo" ref={box}
        onBlur={(e) => { if (!box.current?.contains(e.relatedTarget)) setOpen(false); }}>
        <div className="combo-input">
          <MapPin size={15} />
          <input type="text" value={value.city} disabled={!value.country} autoComplete="off" aria-label="City"
            role="combobox" aria-expanded={open} aria-autocomplete="list"
            placeholder={value.country ? 'Start typing a city…' : 'Choose a country first'}
            onFocus={() => setOpen(true)} onKeyDown={onKey}
            onChange={(e) => { onChange({ ...value, city: e.target.value }); setOpen(true); }} />
        {open && value.country && (suggestions.length > 0 || value.city.trim()) && (
          <ul className="combo-list" role="listbox">
            {suggestions.map((s, i) => (
              <li key={`${s.name}-${i}`}>
                <button type="button" role="option" aria-selected={i === active} className={i === active ? 'active' : ''}
                  onMouseDown={(e) => e.preventDefault()} onClick={() => pick(s.name)}>
                  <span>{s.name}</span>
                  <small>{s.population >= 1e6 ? `${(s.population / 1e6).toFixed(1)}M people` : `${Math.round(s.population / 1e3)}k people`}</small>
                </button>
              </li>
            ))}
            {value.city.trim() && !exact && (
              <li className="combo-note">Not listed? &ldquo;{value.city.trim()}&rdquo; will be added as a new city.</li>
            )}
          </ul>
        )}
        </div>
        {hint && <small className="hint">{hint}</small>}
      </div>
    </div>
  );
}
