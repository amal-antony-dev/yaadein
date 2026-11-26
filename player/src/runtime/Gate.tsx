// A published gift's front door: the lock screen (a personal question or a password), or a countdown before the
// reveal time. The server checks the answer and the time; only then does the scene and its texts download.
// The unlock tap also wakes audio (phones only allow sound after a tap).
import { Howler } from "howler";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import type { Manifest, Script } from "./types";

export interface GiftConfig {
  code: string; api: string; title: string; reveal_at: string | null; preview: string;
  lock: { kind: "question" | "password"; question: string | null; hint: string | null };
}
export interface Content { scene: Script; manifest: Manifest; media: Record<string, string> }

const TOKEN = (code: string) => `yaadein:${code}:token`;

async function fetchContent(cfg: GiftConfig, token: string): Promise<Content | null> {
  const r = await fetch(`${cfg.api}/content`, { headers: { Authorization: `Bearer ${token}` } });
  if (r.status === 401) return null;
  if (!r.ok) throw new Error(`content ${r.status}`);
  return r.json();
}

export function Gate({ cfg, children }: { cfg: GiftConfig; children: (c: Content) => ReactNode }) {
  const [content, setContent] = useState<Content | null>(null);
  const [checking, setChecking] = useState(true);
  const [now, setNow] = useState(Date.now());
  const revealAt = cfg.reveal_at ? Date.parse(cfg.reveal_at) : 0;

  useEffect(() => {   // already unlocked in this tab (a reload)? then open straight away
    const token = sessionStorage.getItem(TOKEN(cfg.code));
    (token ? fetchContent(cfg, token).catch(() => null) : Promise.resolve(null))
      .then((c) => { if (c) setContent(c); }).finally(() => setChecking(false));
  }, [cfg]);
  useEffect(() => {
    if (revealAt <= now) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [revealAt, now]);
  useEffect(() => { (window as any).__yaadein.locked = !content; }, [content]);

  if (content) return <>{children(content)}</>;
  if (checking) return <div className="gate" />;
  if (revealAt > now) return <Countdown cfg={cfg} ms={revealAt - now} />;
  return <Lock cfg={cfg} onOpen={setContent} />;
}

function Lock({ cfg, onOpen }: { cfg: GiftConfig; onOpen: (c: Content) => void }) {
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!answer.trim() || busy) return;
    wakeAudio();
    setBusy(true); setError(null);
    try {
      const r = await fetch(`${cfg.api}/unlock`, { method: "POST", headers: { "Content-Type": "application/json" },
                                                   body: JSON.stringify({ answer }) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) { setError(data.detail ?? "Something went wrong. Please try again."); return; }
      sessionStorage.setItem(TOKEN(cfg.code), data.token);
      const c = await fetchContent(cfg, data.token);
      if (c) onOpen(c); else setError("Something went wrong. Please try again.");
    } catch {
      setError("You seem to be offline. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const question = cfg.lock.kind === "question" ? cfg.lock.question : "This gift has a password.";
  return (
    <div className="gate" data-testid="lock">
      <form className="gate-card" onSubmit={submit}>
        <p className="gate-title">{cfg.title}</p>
        <label htmlFor="answer" className="gate-question">{question}</label>
        {cfg.lock.hint && <p className="gate-hint">{cfg.lock.hint}</p>}
        <input id="answer" data-testid="answer" autoComplete="off" autoCapitalize="off" spellCheck={false} maxLength={200}
               type={cfg.lock.kind === "password" ? "password" : "text"} value={answer} onChange={(e) => setAnswer(e.target.value)} />
        <button type="submit" data-testid="open" disabled={busy || !answer.trim()}>{busy ? "Opening…" : "Open"}</button>
        {error && <p className="gate-error" data-testid="lock-error" role="alert">{error}</p>}
      </form>
    </div>
  );
}

function Countdown({ cfg, ms }: { cfg: GiftConfig; ms: number }) {
  const s = Math.max(0, Math.floor(ms / 1000));
  const parts = [[Math.floor(s / 86400), "day"], [Math.floor(s / 3600) % 24, "hour"], [Math.floor(s / 60) % 60, "minute"], [s % 60, "second"]]
    .filter(([n], i, all) => n || i === all.length - 1 || all.slice(0, i).some(([m]) => m))
    .map(([n, unit]) => `${n} ${unit}${n === 1 ? "" : "s"}`);
  const when = new Date(Date.parse(cfg.reveal_at!)).toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" });
  return (
    <div className="gate" data-testid="countdown">
      <div className="gate-card">
        <p className="gate-title">{cfg.title}</p>
        <p className="gate-question">This gift opens on {when}.</p>
        <p className="gate-hint">{parts.join(", ")} to go</p>
      </div>
    </div>
  );
}

/** Called from the unlock tap: sets up and resumes the audio context while we still have the user's gesture. */
function wakeAudio() {
  try { Howler.volume(Howler.volume()); void Howler.ctx?.resume(); } catch { /* no audio: the gift still plays */ }
}
