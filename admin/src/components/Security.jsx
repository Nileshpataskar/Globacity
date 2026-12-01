import { useCallback, useEffect, useState } from 'react';
import { Copy, LockKeyhole, LogOut, MonitorSmartphone, RefreshCw, ShieldCheck, ShieldOff } from 'lucide-react';
import { api, tokens } from '../api.js';
import { F } from '../resources.js';
import { Spinner, useSession, BtnSpinner } from '../session.jsx';

/** Groups a base32 secret in fours so it is easy to type into an authenticator app. */
const groupSecret = (s) => (s || '').replace(/(.{4})/g, '$1 ').trim();

const cleanCode = (v) => v.replace(/[^\d ]/g, '');

/** Account security: two-factor authentication and signed-in devices. */
export default function Security() {
  return (
    <>
      <div className="page-head">
        <span className="page-icon"><LockKeyhole size={22} /></span>
        <div className="grow">
          <h1>Account security</h1>
          <p className="muted" style={{ margin: '2px 0 0' }}>Protect your admin account and see where you are signed in.</p>
        </div>
      </div>
      <div className="grid" style={{ maxWidth: 820 }}>
        <TwoFactorCard />
        <SessionsCard />
      </div>
    </>
  );
}

function CodeField({ value, onChange, label = 'Code from the app' }) {
  return (
    <label className="field" style={{ maxWidth: 240 }}>
      <span>{label}</span>
      <input type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={7} placeholder="123456" className="code-input"
        value={value} onChange={(e) => onChange(cleanCode(e.target.value))} required />
    </label>
  );
}

function TwoFactorCard() {
  const { user, reload, notify, twoFactor } = useSession();
  const enabled = !!user?.two_factor_enabled;
  const required = twoFactor?.code === 'two_factor_setup_required' || user?.two_factor_setup_required;
  const [setup, setSetup] = useState(null); // {secret, otpauth_uri, qr_svg}
  const [disabling, setDisabling] = useState(false);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const run = async (fn) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const start = () => run(async () => {
    setCode('');
    setSetup(await api.post('/me/2fa/setup/'));
  });

  const enable = (e) => {
    e.preventDefault();
    run(async () => {
      const res = await api.post('/me/2fa/enable/', { code: code.replace(/\s/g, '') }, { device: true });
      // Turning 2FA on signs out every other device and returns new tokens for this one.
      tokens.save(res.access, res.refresh);
      setSetup(null);
      setCode('');
      notify('Two-factor authentication is on. Other devices were signed out.');
      await reload({ quiet: true });
    });
  };

  const disable = (e) => {
    e.preventDefault();
    run(async () => {
      const res = await api.post('/me/2fa/disable/', { code: code.replace(/\s/g, '') });
      setDisabling(false);
      setCode('');
      notify(res?.detail || 'Two-factor authentication is off.');
      await reload({ quiet: true });
    });
  };

  const copySecret = async () => {
    try {
      await navigator.clipboard.writeText(setup.secret);
      notify('Key copied');
    } catch {
      notify('Copy failed: select the key and copy it manually', true);
    }
  };

  return (
    <section className="card card-pad fade-up">
      <div className="row" style={{ marginBottom: 6 }}>
        <ShieldCheck size={18} style={{ color: 'var(--primary)' }} />
        <h2 style={{ flex: 1 }}>Two-factor authentication</h2>
        {enabled ? <span className="badge success">On</span> : <span className="badge warning">Off</span>}
      </div>
      <p className="muted" style={{ margin: '0 0 16px' }}>
        {enabled
          ? 'When you sign in, you enter your password (or phone code) and then a 6-digit code from your authenticator app.'
          : 'Add a second step to sign-in: a 6-digit code from an authenticator app on your phone. Someone who learns your password still cannot get in.'}
      </p>
      {required && !enabled && (
        <div className="alert warning" style={{ cursor: 'default', transform: 'none' }}>
          <LockKeyhole size={18} />
          <span>Your organisation requires two-factor authentication for admin accounts. Turn it on below to unlock the dashboard.</span>
        </div>
      )}
      {error && <div className="error-box">{error}</div>}

      {!enabled && !setup && (
        <button className="btn primary" disabled={busy} onClick={start}>
          {busy ? <><BtnSpinner /> Preparing…</> : <><ShieldCheck size={16} /> Turn on two-factor authentication</>}
        </button>
      )}

      {!enabled && setup && (
        <div className="totp-setup">
          <img className="qr" src={setup.qr_svg} alt="QR code to add GlobaCity to your authenticator app" width="200" height="200" />
          <div style={{ minWidth: 0 }}>
            <ol className="steps">
              <li>Install <b>Google Authenticator</b> or <b>Microsoft Authenticator</b> on your phone.</li>
              <li>In the app, tap <b>+</b> and choose <b>Scan a QR code</b>, then scan this code.</li>
              <li>Can&apos;t scan? Choose <b>Enter a setup key</b> and type this key (time-based):</li>
            </ol>
            <div className="secret-box">
              <code>{groupSecret(setup.secret)}</code>
              <button type="button" className="btn ghost sm" onClick={copySecret} title="Copy key"><Copy size={14} /></button>
            </div>
            <form onSubmit={enable} style={{ marginTop: 16 }}>
              <CodeField value={code} onChange={setCode} label="4. Enter the 6-digit code the app shows" />
              <div className="row">
                <button className="btn primary" disabled={busy || code.replace(/\s/g, '').length < 6}>
                  {busy ? <><BtnSpinner /> Checking…</> : 'Verify & turn on'}
                </button>
                <button type="button" className="btn ghost" onClick={() => { setSetup(null); setError(null); }}>Cancel</button>
              </div>
              <small className="hint">Turning it on signs you out on every other device.</small>
            </form>
          </div>
        </div>
      )}

      {enabled && !disabling && (
        <button className="btn danger" onClick={() => { setDisabling(true); setCode(''); setError(null); }}>
          <ShieldOff size={16} /> Turn off
        </button>
      )}
      {enabled && disabling && (
        <form onSubmit={disable}>
          <CodeField value={code} onChange={setCode} label="Enter a current code to turn it off" />
          <div className="row">
            <button className="btn danger" disabled={busy || code.replace(/\s/g, '').length < 6}>
              {busy ? <><BtnSpinner /> Turning off…</> : 'Turn off two-factor authentication'}
            </button>
            <button type="button" className="btn ghost" onClick={() => { setDisabling(false); setError(null); }}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}

function SessionsCard() {
  const { notify } = useSession();
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null); // id being signed out, or 'others'

  const load = useCallback(async () => {
    setError(null);
    try {
      setRows(await api.get('/me/sessions/'));
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const act = async (id, fn) => {
    setBusy(id);
    try {
      const res = await fn();
      notify(res?.detail || 'Done');
      await load();
    } catch (e) {
      notify(e.message, true);
    } finally {
      setBusy(null);
    }
  };

  const others = (rows || []).filter((r) => !r.is_current);

  return (
    <section className="card fade-up">
      <div className="row card-pad" style={{ paddingBottom: 12 }}>
        <MonitorSmartphone size={18} style={{ color: 'var(--primary)' }} />
        <h2 style={{ flex: 1 }}>Signed-in devices</h2>
        <button className="btn sm" onClick={load} title="Refresh"><RefreshCw size={14} /></button>
        {others.length > 0 && (
          <button className="btn danger sm" disabled={!!busy}
            onClick={() => window.confirm('Sign out every other device? They will need to sign in again.')
              && act('others', () => api.post('/me/sessions/sign-out-others/'))}>
            {busy === 'others' ? <><BtnSpinner /> Signing out…</> : <><LogOut size={14} /> Sign out all other devices</>}
          </button>
        )}
      </div>
      {error && <div className="card-pad" style={{ paddingTop: 0 }}><div className="error-box">{error}</div></div>}
      {!error && rows === null && <Spinner />}
      {rows && rows.length === 0 && <div className="empty">No active sessions.</div>}
      {rows && rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Device</th><th>Signed in</th><th>Last active</th><th>Sign-in</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} style={{ cursor: 'default' }}>
                  <td>
                    <div>{r.device || 'Unknown device'}</div>
                    <div className="sub">{r.ip_address ? `IP ${r.ip_address}` : ''}</div>
                  </td>
                  <td>{F.date(r.created_at)}</td>
                  <td>{F.date(r.last_seen_at)}</td>
                  <td>{r.two_factor ? <span className="badge success">With 2FA</span> : <span className="badge">Password / code</span>}</td>
                  <td style={{ textAlign: 'right' }}>
                    {r.is_current ? <span className="badge primary">This device</span> : (
                      <button className="btn ghost sm" disabled={!!busy}
                        onClick={() => act(r.id, () => api.del(`/me/sessions/${r.id}/`))}>
                        {busy === r.id ? <><BtnSpinner /> Signing out…</> : <><LogOut size={14} /> Sign out</>}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
