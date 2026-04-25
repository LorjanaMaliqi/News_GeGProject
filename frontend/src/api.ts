import type { ProcessedRow, RawRow, Status } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000";

export async function fetchStatus(): Promise<Status> {
  const res = await fetch(`${API_BASE}/status`);
  if (!res.ok) throw new Error(`Status failed: ${res.status}`);
  return res.json();
}

export async function runNow(): Promise<void> {
  const res = await fetch(`${API_BASE}/run-now`, { method: "POST" });
  if (!res.ok) throw new Error(`Run-now failed: ${res.status}`);
}

export async function setIntervalSeconds(seconds: number): Promise<Status> {
  const res = await fetch(`${API_BASE}/interval?seconds=${seconds}`, { method: "POST" });
  if (!res.ok) throw new Error(`Set-interval failed: ${res.status}`);
  return fetchStatus();
}

export async function fetchRaw(limit = 200): Promise<RawRow[]> {
  const res = await fetch(`${API_BASE}/news/raw?limit=${limit}`);
  if (!res.ok) throw new Error(`Raw failed: ${res.status}`);
  const data = await res.json();
  return (data.items ?? []) as RawRow[];
}

export async function fetchProcessed(limit = 200): Promise<ProcessedRow[]> {
  const res = await fetch(`${API_BASE}/news/processed?limit=${limit}`);
  if (!res.ok) throw new Error(`Processed failed: ${res.status}`);
  const data = await res.json();
  return (data.items ?? []) as ProcessedRow[];
}

