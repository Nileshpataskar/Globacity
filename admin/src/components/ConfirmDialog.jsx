import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, HelpCircle, Trash2 } from 'lucide-react';

/**
 * In-app confirmation dialog, replacing the browser's window.confirm.
 *
 *   if (!(await confirmDialog({ title: 'Delete 3 flats?', message: '…', confirmLabel: 'Delete', tone: 'danger' }))) return;
 *
 * tone: 'danger' (red, delete / remove), 'warning' (amber, lose changes), 'primary' (default).
 * <DialogHost /> is mounted once at the app root.
 */
let show = null;
const queue = [];

export function confirmDialog(options) {
  const opts = typeof options === 'string' ? { message: options } : options;
  return new Promise((resolve) => {
    if (show) show({ ...opts, resolve });
    else queue.push({ ...opts, resolve }); // host not mounted yet
  });
}

const ICONS = { danger: Trash2, warning: AlertTriangle, primary: HelpCircle };

export function DialogHost() {
  const [dialog, setDialog] = useState(null);
  const confirmBtn = useRef(null);
  const lastFocus = useRef(null);

  useEffect(() => {
    show = (d) => { lastFocus.current = document.activeElement; setDialog(d); };
    if (queue.length) show(queue.shift());
    return () => { show = null; };
  }, []);

  const close = (answer) => {
    dialog?.resolve(answer);
    setDialog(queue.shift() || null);
    lastFocus.current?.focus?.();
  };

  useEffect(() => {
    if (!dialog) return undefined;
    confirmBtn.current?.focus();
    // Capture phase: Escape / Enter answer this dialog only, not a drawer or designer underneath.
    const onKey = (e) => {
      if (e.key === 'Escape') { e.stopImmediatePropagation(); e.preventDefault(); close(false); }
      if (e.key === 'Tab') {
        const items = [...document.querySelectorAll('.confirm-dialog button')];
        const i = items.indexOf(document.activeElement);
        e.preventDefault();
        items[(i + (e.shiftKey ? -1 : 1) + items.length) % items.length]?.focus();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [dialog]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!dialog) return null;
  const tone = dialog.tone || 'primary';
  const Icon = ICONS[tone] || HelpCircle;
  return (
    <div className="confirm-backdrop" onMouseDown={(e) => e.target === e.currentTarget && close(false)}>
      <div className={`confirm-dialog tone-${tone}`} role="alertdialog" aria-modal="true"
        aria-labelledby="confirm-title" aria-describedby={dialog.message ? 'confirm-message' : undefined}>
        <span className="confirm-icon"><Icon size={22} /></span>
        <div className="confirm-text">
          <h2 id="confirm-title">{dialog.title || 'Are you sure?'}</h2>
          {dialog.message && <p id="confirm-message">{dialog.message}</p>}
        </div>
        <div className="confirm-actions">
          <button type="button" className="btn ghost" onClick={() => close(false)}>{dialog.cancelLabel || 'Cancel'}</button>
          <button type="button" ref={confirmBtn} className={`btn ${tone === 'danger' ? 'danger' : 'primary'}`} onClick={() => close(true)}>
            {dialog.confirmLabel || 'OK'}
          </button>
        </div>
      </div>
    </div>
  );
}
