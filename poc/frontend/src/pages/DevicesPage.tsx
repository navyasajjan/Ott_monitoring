import { useCallback, useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import { Icon } from "../components/Icon";

interface Playing {
  device: string; chrome: number | null; run: number | null; project: string; what: string; since: string | null; by: string;
  site?: string; watch?: number; state?: string; muted?: boolean; key?: string;
}
interface Phone { serial: string; model?: string; android?: string; emulator?: boolean; apps?: Record<string, string | null>; playing?: Playing[]; error?: string }
interface Devices { web: { chromes: number; playing: Playing[] }; devices: Phone[]; note: string | null }

const APP_NAME: Record<string, string> = { media3_demo: "Demo player (test streams)" };

const time = (s: string | null) => (s ? (s.includes("T") ? new Date(s).toLocaleTimeString() : s) : "");

/** The coloured status on a device's screen: LIVE (Live Run), Playing (a run's item), Free. */
function Status({ kind, text }: { kind: "live" | "play" | "free" | "warn"; text: string }) {
  return <span className={`dev-status ${kind}`}>{kind === "live" && <span className="live-dot" aria-hidden="true" />}{text}</span>;
}

/** What one device plays now, in a line under its screen. */
function Now({ p }: { p: Playing }) {
  return (
    <div className="small" style={{ display: "flex", gap: 6, alignItems: "baseline", flexWrap: "wrap" }}>
      <b>{p.what}</b>
      <span className="muted">{p.by}{p.run ? <> · <a href={`#monitorrun/${p.run}`}>Run #{p.run}</a></> : null} · {p.project}{p.since ? ` · since ${time(p.since)}` : ""}</span>
    </div>
  );
}

/** Devices (D-127), for the device picked in the top bar, drawn like the real thing: Web = one browser window per Chrome
 * of this computer (Live Run first, then the ones runs use) with its live picture; Android = one phone per emulator or
 * phone adb sees, with its screen now; iOS = not set up yet. */
export function DevicesPage({ device, toast, project }: { device: string; toast: (m: string) => void; project?: string }) {
  const [d, setD] = useState<Devices | null>(null);
  const [loading, setLoading] = useState(false);
  const [at, setAt] = useState<Date | null>(null);  // when it last refreshed; also refreshes the pictures
  const load = useCallback(() => {
    setLoading(true);
    getJSON<Devices>(`/api/devices${project ? `?project=${encodeURIComponent(project)}` : ""}`).then((x) => { setD(x); setAt(new Date()); }).catch((e: Error) => toast(e.message)).finally(() => setLoading(false));
  }, [toast, project]);
  useEffect(() => { load(); const t = window.setInterval(load, 10000); return () => clearInterval(t); }, [load]);
  // D-129: sound / mute for the Live Run Chrome on these speakers, only when someone presses it; the sound check still
  // reads the decoded audio
  const sound = (w: Playing, muted: boolean) => sendJSON("PUT", `/api/devices/live-watch/${w.watch}/sound`, { muted })
    .then(() => { toast(muted ? "Muted here (sound is still checked)" : "Sound on"); load(); })
    .catch((e: Error) => toast(e.message));
  const tick = at?.getTime() ?? 0;

  const head = (count: string, text: string) => (
    <div className="page-head"><div><h1 id="h-dev">Devices · {device}</h1><p><b>{count}</b>. {text}</p></div>
      <div className="actions">{at && <span className="small muted" style={{ whiteSpace: "nowrap" }}>Updated {at.toLocaleTimeString()}</span>}
        <button className="btn btn-sm" onClick={load} disabled={loading} aria-busy={loading}>
          <span className={loading ? "spin" : undefined} style={{ display: "inline-flex" }}><Icon id="i-refresh" /></span>{loading ? "Refreshing…" : "Refresh"}</button></div></div>
  );

  if (!d) return <section className="view on"><div className="glass card">Loading…</div></section>;

  if (device === "iOS") return (
    <section className="view on" aria-labelledby="h-dev">
      {head("0 iOS devices", "Pick Web or Android in the top bar to see those devices.")}
      <div className="phone-row">
        <div className="phone off" aria-label="No iPhone connected"><div className="phone-notch" /><div className="phone-screen"><span>No iPhone yet</span></div></div>
        <p className="small muted" style={{ maxWidth: 420 }}>iOS checks need a Mac, an iPhone and a signed test build of the app (the iOS Simulator cannot play DRM). The same checks and rules will be used.</p>
      </div>
    </section>
  );

  if (device === "Android") {
    const busy = d.devices.filter((v) => v.playing?.length).length;
    return (
      <section className="view on" aria-labelledby="h-dev">
        {head(`${d.devices.length} Android device${d.devices.length === 1 ? "" : "s"} · ${busy} playing · ${d.devices.length - busy} free`,
          "Emulators and phones connected to this computer. Each plays one stream at a time.")}
        {!d.devices.length ? <div className="glass card"><h2>No device</h2><p className="small muted" style={{ margin: 0 }}>{d.note}</p></div> : (
          <div className="phone-grid">
            {d.devices.map((v) => {
              const playing = v.playing ?? [];
              return (
                <div key={v.serial} className="phone-row">
                  <div className={`phone${playing.length ? " busy" : ""}`} aria-label={`Screen of ${v.model ?? v.serial}`}>
                    <div className="phone-notch" />
                    <div className="phone-screen">
                      {v.error ? <span>Not answering</span>
                        : <img src={`/api/devices/${encodeURIComponent(v.serial)}/screen?t=${tick}`} alt={`What ${v.model ?? v.serial} shows now`} />}
                    </div>
                  </div>
                  <div className="phone-info">
                    <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                      <h3 style={{ margin: 0 }}>{v.model ?? v.serial}</h3>
                      {v.error ? <Status kind="warn" text="Not answering" /> : playing.length ? <Status kind="play" text="Playing" /> : <Status kind="free" text="Free" />}
                    </div>
                    <div className="small muted" style={{ margin: "4px 0 12px" }}>
                      <span className="mono">{v.serial}</span>{v.android ? ` · Android ${v.android}` : ""}{v.emulator ? " · emulator" : " · phone"}
                    </div>
                    {v.error ? <p className="small">{v.error}</p> : (
                      <>
                        <div style={{ marginBottom: 12 }}>{playing.length ? playing.map((p, i) => <Now key={i} p={p} />) : <span className="small muted">Nothing playing now</span>}</div>
                        <div className="small muted" style={{ marginBottom: 4 }}>Apps on this device</div>
                        {Object.entries(v.apps ?? {}).map(([k, ver]) => (
                          <div key={k} className="app-line"><span>{APP_NAME[k] ?? k}</span><span className={ver ? "" : "muted"}>{ver ?? "not installed"}</span></div>))}
                        <p className="small muted" style={{ margin: "10px 0 0" }}>The screen refreshes every 10 s. DRM video can look black here; playback is judged by frames shown.</p>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    );
  }

  // Web: the Chromes of this computer; Live Run watchers take the first ones, runs use the rest (a run's lane 1 plays in
  // the first Chrome after the watchers)
  const watchers = d.web.playing.filter((p) => p.chrome == null);
  const inRun = d.web.playing.filter((p) => p.chrome != null);
  const total = Math.max(d.web.chromes, watchers.length);
  const free = Math.max(0, total - watchers.length - inRun.length);
  const slots = Array.from({ length: total }, (_, i) => i + 1);
  return (
    <section className="view on" aria-labelledby="h-dev">
      {head(`${total} Chromes · ${watchers.length} Live Run · ${inRun.length} run${inRun.length === 1 ? "" : "s"} playing · ${free} free`,
        "Google Chrome on this computer. Live Run (non-stop) uses its Chromes first; runs use the rest. On aha the total never goes above its Streams at once setting.")}
      <div className="grid g2">
        {slots.map((n) => {
          const w = n <= watchers.length ? watchers[n - 1] : undefined;
          const now = w ? [] : inRun.filter((p) => p.chrome === n - watchers.length);
          const p = w ?? now[0];
          return (
            <div key={n} className={`browser${w ? " live" : p ? " busy" : ""}`}>
              <div className="browser-bar">
                <span className="browser-dots" aria-hidden="true"><i /><i /><i /></span>
                <span className="browser-tab">Chrome {n}<span className="muted"> · {w ? "Live Run" : "for runs"}</span></span>
              </div>
              <div className="browser-address" title={p?.site ? `https://${p.site}` : undefined}>
                <span aria-hidden="true">{p ? "🔒" : "○"}</span>{p?.site || (p ? p.what : "New tab")}
              </div>
              <div className="browser-screen">
                {w?.key ? <img src={`/api/projects/${w.project}/live-watch/now/${encodeURIComponent(w.key)}?t=${tick}`} alt={`${w.what} now`}
                  onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} onLoad={(e) => { e.currentTarget.style.visibility = "visible"; }} />
                  : p?.chrome != null ? <img src={`/api/devices/web/${p.chrome}/screen?t=${tick}`} alt={`${p.what} now`}  // the run's Chrome, every 5 s
                    onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} onLoad={(e) => { e.currentTarget.style.visibility = "visible"; }} />
                  : <div className="browser-idle"><span>Free · waiting for a run</span></div>}
                {p && <span className="screen-title"><Icon id="i-play" />{p.what}</span>}
                <span className="browser-status">{w ? <Status kind={w.state === "playing" ? "live" : "warn"} text={w.state === "playing" ? "LIVE" : (w.state ?? "LIVE")} />
                  : p ? <Status kind="play" text="Playing" /> : <Status kind="free" text="Free" />}</span>
              </div>
              <div className="browser-foot">
                {p ? <Now p={p} /> : <span className="small muted">Nothing playing now</span>}
                {w && (
                  <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 8, flexWrap: "wrap" }}>
                    {w.watch != null && (
                      <div className="sound-switch" role="group" aria-label="Sound on this computer"
                        title="Only what you hear on this computer changes: the sound check keeps working while muted">
                        <button aria-pressed={!w.muted} onClick={() => w.muted && sound(w, false)}>🔊 Sound</button>
                        <button aria-pressed={!!w.muted} onClick={() => !w.muted && sound(w, true)}>🔇 Mute</button>
                      </div>)}
                    <a className="small" href="#livetv">open Live Run</a>
                  </div>)}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
