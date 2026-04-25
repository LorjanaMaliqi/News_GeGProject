import { useEffect, useMemo, useState } from "react";
import { fetchProcessed, fetchRaw } from "../api";
import type { ProcessedRow, RawRow } from "../types";

function truncate(value: string, max = 220): string {
  const s = (value ?? "").trim();
  if (s.length <= max) return s;
  return `${s.slice(0, max - 3)}...`;
}

function hostnameOf(value: string): string {
  const raw = (value ?? "").trim();
  if (!raw) return "";
  try {
    const u = raw.startsWith("http") ? new URL(raw) : new URL(`https://${raw}`);
    return u.hostname.replace(/^www\./, "");
  } catch {
    return raw.replace(/^https?:\/\//, "").replace(/^www\./, "").split("/")[0] ?? "";
  }
}

function faviconForSource(sourceWebsite: string, articleLink: string): string {
  const host = hostnameOf(sourceWebsite) || hostnameOf(articleLink);
  const key = host.toLowerCase();

  if (key.endsWith("bbc.co.uk") || key.endsWith("bbc.com")) return "https://www.bbc.com/favicon.ico";
  if (key.endsWith("npr.org")) return "https://www.npr.org/favicon.ico";
  if (key.endsWith("theguardian.com")) return "https://www.theguardian.com/favicon.ico";
  if (key.endsWith("apnews.com")) return "https://apnews.com/favicon.ico";

  return `https://www.google.com/s2/favicons?sz=64&domain=${encodeURIComponent(host)}`;
}

function SourceLogo({
  sourceWebsite,
  articleLink
}: {
  sourceWebsite: string;
  articleLink: string;
}): JSX.Element {
  const host = hostnameOf(sourceWebsite) || hostnameOf(articleLink);
  const key = host.toLowerCase();
  const primary = faviconForSource(sourceWebsite, articleLink);
  const fallback = `https://www.google.com/s2/favicons?sz=64&domain=${encodeURIComponent(host)}`;
  const sizeClass = key.endsWith("npr.org") ? "h-[27px] w-[27px]" : "h-7 w-7";

  return (
    <img
      src={primary}
      alt={host ? `${host} logo` : "Source logo"}
      title={host || "Source"}
      className={`${sizeClass} rounded-md border border-brandy/25 bg-white`}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={(e) => {
        const img = e.currentTarget;
        if (img.src !== fallback) img.src = fallback;
      }}
    />
  );
}

type OriginalDotTooltipProps = {
  label: string;
  onOpen: (label: string, rect: DOMRect) => void;
  onClose: () => void;
};

function OriginalDotTooltip({ label, onOpen, onClose }: OriginalDotTooltipProps) {
  const full = (label ?? "").trim();
  if (!full) return null;

  return (
    <span className="inline-flex align-middle">
      <button
        type="button"
        className={
          "ml-2 inline-flex h-4 w-4 items-center justify-center text-brandy/95 " +
          "transition-colors hover:text-[#8c1d1d] focus-visible:outline-none " +
          "focus-visible:ring-2 focus-visible:ring-brandy/35"
        }
        aria-label="Show original text"
        title="Show original"
        onMouseEnter={(e) => onOpen(full, e.currentTarget.getBoundingClientRect())}
        onMouseLeave={onClose}
        onFocus={(e) => onOpen(full, e.currentTarget.getBoundingClientRect())}
        onBlur={onClose}
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none">
          <path
            d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"
            stroke="currentColor"
            strokeWidth="1.8"
            fill="rgba(172, 45, 45, 0.18)"
          />
          <circle cx="12" cy="12" r="2.8" fill="currentColor" />
          <circle cx="13.2" cy="10.9" r="0.7" fill="#ffe1e1" />
        </svg>
      </button>
    </span>
  );
}

export default function NewsTable() {
  const [raw, setRaw] = useState<RawRow[]>([]);
  const [processed, setProcessed] = useState<ProcessedRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);
  const rowsPerPage = 20;
  const [preview, setPreview] = useState<{
    text: string;
    left: number;
    top: number;
    above: boolean;
  } | null>(null);

  const openPreview = (text: string, rect: DOMRect) => {
    const width = Math.min(560, Math.max(300, window.innerWidth * 0.72));
    const margin = 12;
    const left = Math.min(
      Math.max(rect.left, margin),
      window.innerWidth - width - margin
    );
    const above = rect.bottom > window.innerHeight * 0.62;
    const top = above ? rect.top - 10 : rect.bottom + 10;
    setPreview({ text, left, top, above });
  };

  const closePreview = () => setPreview(null);

  const load = async () => {
    setLoading(true);
    try {
      const [r, p] = await Promise.all([fetchRaw(200), fetchProcessed(200)]);
      setRaw(r);
      setProcessed(p);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, []);

  const rows = useMemo(() => {
    const rawById = new Map(raw.map((r) => [r.ID, r]));
    return processed
      .slice()
      .reverse()
      .map((p) => ({ p, r: rawById.get(p.ID) }))
      .slice(0, 120);
  }, [raw, processed]);

  const totalItems = rows.length;
  const totalPages = Math.max(1, Math.ceil(totalItems / rowsPerPage));
  const safePage = Math.min(currentPage, totalPages);
  const startIndex = totalItems === 0 ? 0 : (safePage - 1) * rowsPerPage;
  const endIndex = Math.min(startIndex + rowsPerPage, totalItems);
  const pagedRows = rows.slice(startIndex, endIndex);

  useEffect(() => {
    if (currentPage > totalPages) {
      setCurrentPage(totalPages);
    }
  }, [currentPage, totalPages]);

  return (
    <div className="glass rounded-xl">
      <div className="px-4 py-3 pl-5 flex items-center justify-between border-b border-neutral/70 bg-surface/70">
        <div className="text-sm font-medium text-ink">News</div>
        <div className="text-sm text-deep/80">
          {loading ? "Refreshing..." : `${rows.length} items`}
          {error ? ` • ${error}` : ""}
        </div>
      </div>

      <div className="overflow-x-auto overflow-y-visible rounded-b-xl">
        <table className="min-w-[980px] w-full text-sm">
          <thead className="sticky top-0 bg-neutral/20 border-b border-neutral/60">
            <tr className="text-left">
              <th className="px-4 py-3 font-medium text-deep">Source</th>
              <th className="px-4 py-3 font-medium text-deep">Title</th>
              <th className="px-4 py-3 font-medium text-deep">Description</th>
              <th className="px-4 py-3 font-medium text-deep">Created</th>
              <th className="px-4 py-3 font-medium text-deep">Link</th>
            </tr>
          </thead>

          <tbody className="focus-mode-body [&>tr:nth-child(odd)]:bg-white [&>tr:nth-child(even)]:bg-surface">
            {pagedRows.map(({ p }) => (
              <tr
                key={p.ID}
                className="row-accent-hover border-t border-neutral/60 align-top transition-colors"
              >
                <td className="px-4 py-3">
                  <SourceLogo
                    sourceWebsite={p["Source Website"]}
                    articleLink={p["Article Link"]}
                  />
                </td>
                <td className="px-4 py-3 text-ink max-w-[340px]">
                  <span className="text-ink">{truncate(p["Rewritten Title"], 180)}</span>
                  <OriginalDotTooltip
                    label={p["Original Title"]}
                    onOpen={openPreview}
                    onClose={closePreview}
                  />
                </td>
                <td className="px-4 py-3 text-deep/90 max-w-[480px]">
                  <span className="text-deep/90">
                    {truncate(p["Rewritten Description"], 260)}
                  </span>
                  <OriginalDotTooltip
                    label={p["Original Description"]}
                    onOpen={openPreview}
                    onClose={closePreview}
                  />
                </td>
                <td className="px-4 py-3 text-deep/70 whitespace-nowrap">
                  {new Date(p.CreatedAt).toLocaleString()}
                </td>
                <td className="px-4 py-3 whitespace-nowrap">
                  <a
                    className="text-brandy hover:underline"
                    href={p["Article Link"]}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open
                  </a>
                </td>
              </tr>
            ))}

            {totalItems === 0 ? (
              <tr>
                <td className="px-4 py-6 text-deep/80" colSpan={5}>
                  No data yet. Start the backend and click "Run now".
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      <div className="border-t border-neutral/70 px-4 py-2.5 flex items-center justify-between gap-3 text-[12px] text-deep/80">
        <div className="whitespace-nowrap">
          Showing {totalItems === 0 ? 0 : startIndex + 1}-{endIndex} of {totalItems} items
        </div>

        <div className="flex items-center gap-1.5" aria-label="Pagination">
          <button
            type="button"
            className="h-7 min-w-7 rounded-md px-2 text-deep/60 hover:text-ink disabled:opacity-35 disabled:cursor-not-allowed"
            onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
            disabled={safePage === 1 || totalItems === 0}
            aria-label="Previous page"
          >
            &lt;
          </button>

          {Array.from({ length: totalPages }, (_, i) => i + 1).map((page) => (
            <button
              key={page}
              type="button"
              className={
                page === safePage
                  ? "h-7 min-w-7 rounded-md px-2 bg-brandy text-white"
                  : "h-7 min-w-7 rounded-md px-2 text-deep/70 hover:text-ink"
              }
              onClick={() => setCurrentPage(page)}
              aria-current={page === safePage ? "page" : undefined}
            >
              {page}
            </button>
          ))}

          <button
            type="button"
            className="h-7 min-w-7 rounded-md px-2 text-deep/60 hover:text-ink disabled:opacity-35 disabled:cursor-not-allowed"
            onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
            disabled={safePage === totalPages || totalItems === 0}
            aria-label="Next page"
          >
            &gt;
          </button>
        </div>

        <span className="text-[12px] text-deep/60 whitespace-nowrap">Rows per page</span>
      </div>

      {preview ? (
        <div
          role="tooltip"
          className="pointer-events-none fixed z-[120] w-[min(35rem,72vw)] rounded-xl border border-brandy/35 bg-white px-4 py-3 text-sm leading-relaxed text-ink shadow-2xl"
          style={{
            left: preview.left,
            top: preview.top,
            transform: preview.above ? "translateY(-100%)" : undefined,
          }}
        >
          <span className="font-semibold text-brandy">Original:</span> {preview.text}
        </div>
      ) : null}
    </div>
  );
}
