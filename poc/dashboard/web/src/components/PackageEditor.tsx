import { useState } from "react";
import { sendJSON } from "../api/client";
import type { Package, PkgTarget, TestDef } from "../api/types";
import { Badge } from "./Badge";
import { TEST_STATUS } from "../constants/labels";

/** Create or edit a package: name, tests (built / shadow / partly built only), targets from targets.yaml. */
export function PackageEditor({ pkg, tests, targets, onClose, onSaved }: {
  pkg: Package | null; tests: TestDef[]; targets: PkgTarget[]; onClose: () => void; onSaved: (p: Package) => void;
}) {
  const [name, setName] = useState(pkg?.name ?? "");
  const [sel, setSel] = useState<Set<string>>(new Set(pkg?.tests ?? []));
  const [tg, setTg] = useState<Set<string>>(new Set(pkg?.targets ?? []));
  const [err, setErr] = useState("");
  const runnable = tests.filter((t) => t.status === "built" || t.status === "shadow" || t.status === "partial");
  const cats = [...new Set(runnable.map((t) => t.category))];
  const flip = (s: Set<string>, v: string, set: (x: Set<string>) => void) => { const n = new Set(s); if (n.has(v)) n.delete(v); else n.add(v); set(n); };
  const save = () => {
    const body = { name, tests: runnable.filter((t) => sel.has(t.id)).map((t) => t.id), targets: targets.filter((t) => tg.has(t.id)).map((t) => t.id) };
    sendJSON<Package>(pkg ? "PUT" : "POST", pkg ? `/api/packages/${pkg.id}` : "/api/packages", body).then(onSaved).catch((e: Error) => setErr(e.message));
  };
  return (
    <div className="scrim on" role="dialog" aria-modal="true" aria-labelledby="pkgTitle" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog wide glass">
        <h3 id="pkgTitle">{pkg ? "Edit package" : "Create package"}</h3>
        <label className="field">Package name<input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} autoFocus /></label>
        <div className="field">Tests <span className="muted small">· {sel.size} selected · only tests the engine has</span></div>
        <div className="pick">
          {cats.map((c) => (
            <fieldset key={c}><legend>{c}</legend>
              {runnable.filter((t) => t.category === c).map((t) => (
                <label key={t.id} className="check"><input type="checkbox" checked={sel.has(t.id)} onChange={() => flip(sel, t.id, setSel)} />
                  {t.name}{t.status !== "built" && <Badge c={TEST_STATUS[t.status][0]} i={TEST_STATUS[t.status][1]}>{TEST_STATUS[t.status][2]}</Badge>}</label>
              ))}
            </fieldset>
          ))}
        </div>
        <div className="field">Targets <span className="muted small">· from targets.yaml · checked one at a time</span></div>
        <div className="pick">
          {targets.map((t) => (
            <label key={t.id} className="check"><input type="checkbox" checked={tg.has(t.id)} onChange={() => flip(tg, t.id, setTg)} />
              <span className="mono">{t.id}</span><span className="muted small">{t.type}</span></label>
          ))}
        </div>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="row">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!name.trim() || !sel.size || !tg.size} onClick={save}>Save package</button>
        </div>
      </div>
    </div>
  );
}
