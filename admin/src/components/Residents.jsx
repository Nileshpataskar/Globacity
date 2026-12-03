/* Resident detail drawer extras: who else is in the flat, and the approval choices for a pending request
 * (co-owner vs ownership transfer, joining vs ending the current tenancy, tenancy dates). */
import { useState } from 'react';
import { api } from '../api.js';
import { F, leaseBadge, roleLabel } from '../resources.js';
import { Badge, BtnSpinner, useSession } from '../session.jsx';
import { confirmDialog } from './ConfirmDialog.jsx';

/** How each "can replace" conflict is offered: [keep-both button, replace button, replace hint]. */
const CHOICES = {
  owner_exists: {
    keep: 'Approve as co-owner', keepHint: 'The current owners stay.',
    replace: 'Transfer ownership', replaceHint: 'For a sale: the current owners and their family move out.',
  },
  tenant_exists: {
    keep: 'Add to current tenancy', keepHint: 'Joins the people already renting the flat.',
    replace: 'End current tenancy & approve', replaceHint: 'The current tenants and their family move out.',
  },
};

export function MembershipPanel({ item, canAct, onDone }) {
  const household = item.household || [];
  const pending = item.status === 'pending';
  const current = item.status === 'approved';
  return (
    <>
      {(pending || current) && (
        <div className="panel-block">
          <h3>{pending ? `Currently in ${item.unit_label}` : 'Others in this flat'}</h3>
          {household.length ? (
            <ul className="people">
              {household.map((h) => (
                <li key={h.id}>
                  <b>{h.name}</b>
                  <Badge value={[roleLabel(h.role), 'primary']} />
                  {!h.is_resident && <Badge value={[h.role === 'owner' ? 'Lives elsewhere (rented out)' : 'Lives elsewhere', 'info']} />}
                  <Badge value={leaseBadge({ lease_end: h.lease_end, status: 'approved' })} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small" style={{ margin: 0 }}>Nobody else is listed for this flat.</p>
          )}
        </div>
      )}
      {pending && canAct && <ApproveBox item={item} onDone={onDone} />}
    </>
  );
}

function ApproveBox({ item, onDone }) {
  const { notify } = useSession();
  const tenant = item.role === 'tenant';
  const conflicts = item.conflicts || [];
  const notReady = conflicts.some((c) => c.code === 'unit_not_ready');
  const choice = conflicts.map((c) => c.can_replace && CHOICES[c.code]).find(Boolean);
  const [leaseStart, setLeaseStart] = useState(item.lease_start || '');
  const [leaseEnd, setLeaseEnd] = useState(item.lease_end || '');
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const name = F.userName(item);
  // Who a replace moves out: the current owners (or tenants), plus their family.
  const replaced = (item.household || []).filter((h) => h.role === item.role).map((h) => h.name);
  const residentOwners = (item.household || []).filter((h) => h.role === 'owner' && h.is_resident);

  const approve = async (replace) => {
    if (tenant && leaseStart && leaseEnd && leaseEnd <= leaseStart) {
      setError('The tenancy end date must be after the start date.');
      return;
    }
    if (replace) {
      const who = replaced.length ? replaced.join(', ') : `the current ${item.role}s`;
      const what = item.role === 'owner'
        ? `Transfer ownership of ${item.unit_label} to ${name}?`
        : `End the current tenancy of ${item.unit_label} and approve ${name}?`;
      const ok = await confirmDialog({
        title: what, tone: 'warning', confirmLabel: item.role === 'owner' ? 'Transfer ownership' : 'End tenancy and approve',
        message: `${who} and their family will be moved out of the flat and notified.`,
      });
      if (!ok) return;
    }
    setBusy(replace ? 'replace' : 'keep');
    setError(null);
    try {
      const body = { replace };
      if (tenant && leaseStart) body.lease_start = leaseStart;
      if (tenant && leaseEnd) body.lease_end = leaseEnd;
      const res = await api.post(`/manage/memberships/${item.id}/approve/`, body);
      const out = res.moved_out || [];
      notify(`Approved. ${name} has been notified.${out.length ? ` Moved out of the flat: ${out.join(', ')}.` : ''}`);
      onDone();
    } catch (e) {
      setError(e.message);
      setBusy(null);
    }
  };

  const button = (replace, label, tone) => (
    <button className={`btn ${tone}`} disabled={!!busy || notReady} onClick={() => approve(replace)}>
      {busy === (replace ? 'replace' : 'keep') && <BtnSpinner />}{label}
    </button>
  );

  return (
    <div className="panel-block approve-box">
      <h3 style={{ marginBottom: 10 }}>Approve this request</h3>
      {error && <div className="error-box">{error}</div>}
      {notReady && (
        <p className="muted small" style={{ marginTop: 0 }}>
          The flat isn't ready for residents yet. Change its status to Ready on the Flats page, then approve.
        </p>
      )}
      {tenant && (
        <>
          <div className="pair">
            <label className="field">
              <span>Tenancy starts</span>
              <input type="date" value={leaseStart} onChange={(e) => setLeaseStart(e.target.value)} disabled={notReady} />
            </label>
            <label className="field">
              <span>Tenancy ends</span>
              <input type="date" value={leaseEnd} onChange={(e) => setLeaseEnd(e.target.value)} disabled={notReady} />
            </label>
          </div>
          <p className="hint" style={{ marginTop: -8, marginBottom: 12 }}>
            Optional. You get a reminder 30 days before the tenancy ends.
            {residentOwners.length > 0 && ` ${residentOwners.map((o) => o.name).join(', ')} will be marked as living elsewhere, so visitor calls go to the tenant.`}
          </p>
        </>
      )}
      {choice ? (
        <div className="choices">
          {button(false, choice.keep, 'success')}
          <p className="hint choice-hint">{choice.keepHint}</p>
          {button(true, choice.replace, 'warning')}
          <p className="hint choice-hint">{choice.replaceHint}{replaced.length ? ` (${replaced.join(', ')})` : ''}</p>
        </div>
      ) : (
        <div className="choices">{button(false, 'Approve', 'success')}</div>
      )}
    </div>
  );
}
