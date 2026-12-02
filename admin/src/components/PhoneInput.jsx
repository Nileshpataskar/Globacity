import { useEffect, useMemo, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { request } from '../api.js';

/**
 * Phone number with a country picker: choose the country (flag + dialling code), type only the local digits.
 * The value is always international format ("+971501234567") or "" when empty.
 * Countries are the ones the server supports (the same list the mobile apps use).
 */
let cache = null;
let pending = null;
export function loadPhoneCountries() {
  if (cache) return Promise.resolve(cache);
  pending ||= request('GET', '/countries/', undefined, { auth: false })
    .then((list) => { cache = [...list].sort((a, b) => a.name.localeCompare(b.name)); return cache; })
    .catch((e) => { pending = null; throw e; });
  return pending;
}

const SAVED = 'ga_phone_country';
const saved = () => { try { return localStorage.getItem(SAVED); } catch { return null; } };
const remember = (iso2) => { try { localStorage.setItem(SAVED, iso2); } catch { /* ignore */ } };

const flag = (iso2) => String.fromCodePoint(...[...iso2.toUpperCase()].map((ch) => 0x1f1e6 + ch.charCodeAt(0) - 65));

/** Splits "+9198…" into its country and local digits (longest matching dialling code wins). */
export function splitPhone(value, countries) {
  const v = String(value || '').replace(/[^\d+]/g, '').replace(/^00/, '+');
  if (!v.startsWith('+')) return { country: null, digits: v.replace(/\D/g, '') };
  const match = [...(countries || [])].sort((a, b) => b.phone_code.length - a.phone_code.length)
    .find((c) => v.startsWith(c.phone_code));
  return match ? { country: match, digits: v.slice(match.phone_code.length) } : { country: null, digits: v.slice(1) };
}

/** Why the number can't be saved yet, or null. Used by forms before submitting. */
export function phoneProblem(value) {
  if (!value) return null;
  const { country, digits } = splitPhone(value, cache);
  if (!cache) return null; // list not loaded: the server still checks
  if (!country) return 'Choose the country of the phone number';
  if (digits.length !== country.phone_number_length) {
    return `${country.name} numbers have ${country.phone_number_length} digits after ${country.phone_code} (you entered ${digits.length})`;
  }
  return null;
}

/** Groups digits for reading: 50 123 4567, 98123 45678. */
function group(digits, length) {
  if (!digits) return '';
  const parts = length === 10 ? [5, 5] : length === 9 ? [2, 3, 4] : length === 8 ? [4, 4] : [3, 3, 4];
  const out = [];
  let i = 0;
  for (const n of parts) {
    if (i >= digits.length) break;
    out.push(digits.slice(i, i + n));
    i += n;
  }
  if (i < digits.length) out.push(digits.slice(i));
  return out.join(' ');
}

export default function PhoneInput({ value, onChange, defaultCountry, id, autoFocus, required }) {
  const [countries, setCountries] = useState(cache);
  const [iso, setIso] = useState(null); // chosen country before any digits are typed
  useEffect(() => { if (!cache) loadPhoneCountries().then(setCountries).catch(() => setCountries([])); }, []);

  const parsed = useMemo(() => splitPhone(value, countries), [value, countries]);
  const country = parsed.country
    || countries?.find((c) => c.iso2 === iso)
    || countries?.find((c) => c.iso2 === defaultCountry)
    || countries?.find((c) => c.iso2 === saved())
    || countries?.[0] || null;
  const digits = parsed.digits;
  const max = country?.phone_number_length || 15;
  const emit = (c, d) => onChange(d ? `${c?.phone_code || '+'}${d}` : '');

  const typed = (raw) => {
    // A pasted full number ("+971 50 123 4567" or "0097150…") also switches the country.
    if (/^\s*(\+|00)/.test(raw)) {
      const full = splitPhone(raw, countries);
      if (full.country) { setIso(full.country.iso2); return emit(full.country, full.digits.slice(0, full.country.phone_number_length)); }
    }
    let d = raw.replace(/\D/g, '');
    if (d.length > max && d.startsWith('0')) d = d.replace(/^0+/, ''); // local trunk prefix, e.g. 050…
    emit(country, d.slice(0, max));
  };

  const short = digits && digits.length < max;
  return (
    <div className={`phone-input${short ? ' incomplete' : ''}`}>
      <label className="phone-country" title={country ? `${country.name} (${country.phone_code})` : 'Country'}>
        <span aria-hidden="true">{country ? `${flag(country.iso2)} ${country.phone_code}` : '…'}</span>
        <ChevronDown size={14} aria-hidden="true" />
        <select aria-label="Country code" value={country?.iso2 || ''} disabled={!countries?.length}
          onChange={(e) => {
            const c = countries.find((x) => x.iso2 === e.target.value);
            setIso(c.iso2);
            remember(c.iso2);
            emit(c, digits.slice(0, c.phone_number_length));
          }}>
          {(countries || []).map((c) => <option key={c.iso2} value={c.iso2}>{flag(c.iso2)} {c.name} ({c.phone_code})</option>)}
        </select>
      </label>
      <input id={id} type="tel" inputMode="numeric" autoComplete="tel-national" autoFocus={autoFocus} required={required}
        placeholder={`${max} digits`}
        aria-label="Phone number" value={group(digits, max)} onChange={(e) => typed(e.target.value)} />
      <span className="phone-count" aria-live="polite">{digits.length}/{max}</span>
    </div>
  );
}
