/** "Pause all checks?" confirm: creates runs/PAUSE through the API. */
export function PauseDialog({ open, onClose, onConfirm }: { open: boolean; onClose: () => void; onConfirm: () => void }) {
  return (
    <div className={`scrim${open ? " on" : ""}`} role="dialog" aria-modal="true" aria-labelledby="dlgTitle" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog glass">
        <h3 id="dlgTitle">Pause all checks?</h3>
        <p>Creates <span className="mono">runs/PAUSE</span>: cron and check.py start no new runs. The run in progress finishes. This is logged to the audit log.</p>
        <div className="row">
          <button className="btn" onClick={() => onClose()}>Cancel</button>
          {open && <button className="btn btn-primary" autoFocus onClick={onConfirm}>Pause checks</button>}
        </div>
      </div>
    </div>
  );
}
