import { useState } from 'react';
import { ArrowLeft, ArrowRight, Building2, KeyRound, LockKeyhole, ReceiptText, ShieldCheck, Smartphone, Users } from 'lucide-react';
import PhoneInput, { phoneProblem } from './PhoneInput.jsx';
import { api, tokens } from '../api.js';
import { useSession, BtnSpinner } from '../session.jsx';
import { Wordmark } from './Brand.jsx';

/** Password login (e.g. "admin") or one-time code to the phone (tower admins, managers). */
export default function Login() {
  const { reload, error: sessionError } = useSession();
  const [mode, setMode] = useState('password');
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [codeSent, setCodeSent] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  // Second step for accounts with two-factor authentication: {ticket, detail}
  const [twoFactor, setTwoFactor] = useState(null);
  const [authCode, setAuthCode] = useState('');

  const attempt = async (fn) => {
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

  const signedIn = async (res) => {
    if (res.two_factor_required) {
      setAuthCode('');
      setTwoFactor({ ticket: res.ticket, detail: res.detail });
      return;
    }
    tokens.save(res.access, res.refresh);
    // Always start on the Overview after signing in, whatever page the address bar pointed to.
    window.location.hash = '#/overview';
    await reload();
  };

  const SIGN_IN = { auth: false, device: true };

  const loginPassword = (e) => {
    e.preventDefault();
    attempt(async () => signedIn(await api.post('/auth/login/', { identifier: identifier.trim(), password }, SIGN_IN)));
  };

  const restart = (message = null) => {
    setTwoFactor(null);
    setAuthCode('');
    setCodeSent(null);
    setCode('');
    setError(message);
  };

  const verifyTwoFactor = (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    api.post('/auth/2fa/verify/', { ticket: twoFactor.ticket, code: authCode.replace(/\s/g, '') }, SIGN_IN)
      .then(signedIn)
      .then(() => setBusy(false))
      .catch((err) => {
        setBusy(false);
        // The ticket lasts 5 minutes: start again from the password / phone code.
        if (err.code === 'ticket') restart(err.data?.ticket?.[0] || err.data?.ticket || 'Sign-in expired. Please start again.');
        else setError(err.message);
      });
  };

  const sendCode = (e) => {
    e.preventDefault();
    const problem = phone ? phoneProblem(phone) : 'Enter your mobile number';
    if (problem) return setError(problem);
    attempt(async () => {
      const res = await api.post('/auth/otp/request/', { phone: phone.replace(/\s/g, '') }, { auth: false });
      setCodeSent(res);
    });
  };

  const verify = (e) => {
    e.preventDefault();
    attempt(async () => signedIn(await api.post('/auth/otp/verify/', { phone: phone.replace(/\s/g, ''), code: code.trim() }, SIGN_IN)));
  };

  return (
    <div className="login-split">
      <aside className="login-hero">
        <span className="blob b1" />
        <span className="blob b2" />
        <div style={{ position: 'relative' }}><Wordmark size={22} onDark /></div>
        <div className="hero-body">
          <h1>Run your community<br />from one place.</h1>
          <p>Approvals, towers, bills, help desk and security for every building you manage.</p>
          <div className="hero-points stagger">
            {[
              [Users, 'Approve residents tower by tower'],
              [Building2, 'Set up towers and flats in seconds'],
              [ReceiptText, 'Bill every flat and track dues'],
              [ShieldCheck, 'Visitors, SOS alerts and incidents'],
            ].map(([Icon, text]) => (
              <div className="hero-point" key={text}><span className="ic"><Icon size={18} /></span>{text}</div>
            ))}
          </div>
        </div>
        <div className="hero-foot">© GlobaCity · Admin dashboard</div>
      </aside>

      <main className="login-pane">
        <div className="login-card fade-up">
          {twoFactor ? (
            <>
              <span className="page-icon" style={{ marginBottom: 16 }}><LockKeyhole size={22} /></span>
              <h2>Two-step verification</h2>
              <p className="muted" style={{ margin: '6px 0 22px' }}>
                {twoFactor.detail || 'Enter the 6-digit code from your authenticator app.'}
              </p>
            </>
          ) : (
            <>
              <h2>Welcome back</h2>
              <p className="muted" style={{ margin: '6px 0 22px' }}>Sign in as a community admin, tower admin, manager, finance admin or auditor.</p>
              <div className="tabs" style={{ marginBottom: 20 }}>
                <button className={mode === 'password' ? 'active' : ''} onClick={() => { setMode('password'); setError(null); }}>
                  <KeyRound size={15} /> Password
                </button>
                <button className={mode === 'otp' ? 'active' : ''} onClick={() => { setMode('otp'); setError(null); }}>
                  <Smartphone size={15} /> Phone code
                </button>
              </div>
            </>
          )}
          {(error || sessionError) && <div className="error-box">{error || sessionError}</div>}

          {twoFactor ? (
            <form onSubmit={verifyTwoFactor}>
              <label className="field"><span>Authenticator code</span>
                <input type="text" inputMode="numeric" autoComplete="one-time-code" autoFocus maxLength={7} placeholder="123456"
                  className="code-input" value={authCode} onChange={(e) => setAuthCode(e.target.value.replace(/[^\d ]/g, ''))} required />
                <small className="hint">Open Google Authenticator or Microsoft Authenticator and enter the current code for GlobaCity.</small>
              </label>
              <button className="btn primary block" disabled={busy || authCode.replace(/\s/g, '').length < 6}>
                {busy ? <><BtnSpinner /> Verifying…</> : <>Verify &amp; sign in <ArrowRight size={17} /></>}
              </button>
              <button type="button" className="btn ghost block" style={{ marginTop: 8 }} onClick={() => restart()}>
                <ArrowLeft size={16} /> Back to sign in
              </button>
            </form>
          ) : mode === 'password' ? (
            <form onSubmit={loginPassword}>
              <label className="field"><span>Username, phone or email</span>
                <input type="text" autoFocus value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder="admin" required />
              </label>
              <label className="field"><span>Password</span>
                <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
              </label>
              <button className="btn primary block" disabled={busy}>{busy ? <><BtnSpinner /> Signing in…</> : <>Sign in <ArrowRight size={17} /></>}</button>
            </form>
          ) : !codeSent ? (
            <form onSubmit={sendCode}>
              <div className="field"><span>Mobile number</span>
                <PhoneInput value={phone} onChange={setPhone} autoFocus />
                <small className="hint">The phone number your community admin added you with.</small>
              </div>
              <button className="btn primary block" disabled={busy}>{busy ? <><BtnSpinner /> Sending…</> : <>Send code <ArrowRight size={17} /></>}</button>
            </form>
          ) : (
            <form onSubmit={verify}>
              {codeSent.debug_code && <div className="info-box">Test mode: your code is <b>{codeSent.debug_code}</b></div>}
              <label className="field"><span>Code sent to {phone}</span>
                <input type="text" inputMode="numeric" autoFocus value={code} onChange={(e) => setCode(e.target.value)} required />
              </label>
              <button className="btn primary block" disabled={busy}>{busy ? <><BtnSpinner /> Verifying…</> : <>Verify &amp; sign in <ArrowRight size={17} /></>}</button>
              <button type="button" className="btn ghost block" style={{ marginTop: 8 }} onClick={() => { setCodeSent(null); setCode(''); }}>
                Use a different number
              </button>
            </form>
          )}
        </div>
      </main>
    </div>
  );
}
