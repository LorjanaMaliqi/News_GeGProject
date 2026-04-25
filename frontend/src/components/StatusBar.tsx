import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchStatus, runNow, setIntervalSeconds } from "../api";
import type { Status } from "../types";

function fmt(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function relative(iso: string | null, nowMs: number): string {
  if (!iso) return "—";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "—";

  const diffSec = Math.max(0, Math.round((nowMs - then) / 1000));
  if (diffSec < 10) return "just now";
  if (diffSec < 60) return `${diffSec}s ago`;

  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins} min ago`;

  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;

  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

const INTERVAL_OPTIONS = [60, 300, 600] as const;

export default function StatusBar() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [changingInterval, setChangingInterval] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const loadStatus = useCallback(async () => {
    try {
      const s = await fetchStatus();
      setStatus(s);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  const liveLabel = useMemo(() => {
    if (!status) return "Status: Loading…";
    if (status.running) return "Live Status: Scraping…";
    if (status.last_error) return "Live Status: Attention needed";
    return "Live Status: OK";
  }, [status]);

  useEffect(() => {
    void loadStatus();
    const t = setInterval(loadStatus, 10_000);
    return () => {
      clearInterval(t);
    };
  }, [loadStatus]);

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const onRun = async () => {
    setBusy(true);
    try {
      await runNow();
      await loadStatus();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const onChangeInterval = async (seconds: number) => {
    setChangingInterval(true);
    try {
      const s = await setIntervalSeconds(seconds);
      setStatus(s);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setChangingInterval(false);
    }
  };

  const issue = status?.last_error ?? error;
  const nextRunMs = status?.next_run_at ? new Date(status.next_run_at).getTime() : Number.NaN;
  const intervalMs = (status?.interval_seconds ?? 0) * 1000;
  const remainingMs = Number.isNaN(nextRunMs) ? 0 : Math.max(0, nextRunMs - nowMs);
  const progress = intervalMs > 0 ? Math.min(1, Math.max(0, 1 - remainingMs / intervalMs)) : 0;

  useEffect(() => {
    if (!Number.isFinite(nextRunMs) || status?.running) return;
    if (remainingMs > 1200) return;
    const timeout = setTimeout(() => {
      void loadStatus();
    }, Math.max(250, remainingMs + 150));
    return () => clearTimeout(timeout);
  }, [loadStatus, nextRunMs, remainingMs, status?.running]);

  const liveDotClass = issue
    ? "status-dot status-dot-issue"
    : status?.running
      ? "status-dot status-dot-running"
      : "status-dot status-dot-ok";

  return (
    <div className="glass rounded-xl px-4 py-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between relative overflow-hidden">
      <div className="flex items-center gap-3 min-w-0">
        <span className={`chip ${issue ? "chip-accent" : ""}`}>
          <span aria-hidden="true" className={`${liveDotClass} mr-2`} />
          {liveLabel}
        </span>
        <span
          className="text-sm text-deep truncate"
          title={fmt(status?.last_scrape_finished_at ?? null)}
        >
          Last scrape: {relative(status?.last_scrape_finished_at ?? null, nowMs)}
        </span>
      </div>
      <div className="flex items-center gap-3">
        {issue ? <span className="text-sm text-brandy">Issue: {issue}</span> : null}
        <label className="text-sm text-deep/70 inline-flex items-center gap-1">
          Interval:
          <select
            className="rounded-md border border-neutral/80 bg-white/80 px-2 py-1 text-sm text-brandy focus:outline-none focus:ring-2 focus:ring-brandy/30"
            value={status?.interval_seconds ?? 300}
            onChange={(e) => void onChangeInterval(Number(e.target.value))}
            disabled={changingInterval || status?.running || busy}
            aria-label="Scrape interval"
          >
            {INTERVAL_OPTIONS.map((seconds) => (
              <option key={seconds} value={seconds}>
                {seconds}s
              </option>
            ))}
          </select>
        </label>
        <button className="btn-primary" onClick={onRun} disabled={busy || status?.running}>
          {busy || status?.running ? "Running…" : "Run now"}
        </button>
      </div>
      <div className="status-progress-track" aria-hidden="true">
        <div className="status-progress-fill" style={{ transform: `scaleX(${progress})` }} />
      </div>
    </div>
  );
}
