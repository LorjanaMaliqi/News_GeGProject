type Props = {
  value: boolean;
  onChange: (next: boolean) => void;
  tone?: "light" | "dark";
};

export default function ComparisonToggle({ value, onChange, tone = "light" }: Props) {
  const isDark = tone === "dark";
  return (
    <button
      className={[
        "rounded-lg px-3 py-2 text-sm flex items-center gap-2",
        isDark ? "border border-white/25 bg-white/15 text-white" : "glass",
        isDark ? "" : value ? "border border-brandy/40" : "border border-neutral/60"
      ].join(" ")}
      onClick={() => onChange(!value)}
      aria-pressed={value}
      title="Toggle Original vs AI Rewritten"
    >
      <span
        className={[
          "inline-flex h-5 w-9 rounded-full border",
          isDark ? "border-white/25 bg-black/10" : "border-neutral/70 bg-surface/80"
        ].join(" ")}
      >
        <span
          className="h-5 w-5 rounded-full transition-transform"
          style={{
            transform: value ? "translateX(16px)" : "translateX(0px)",
            background: value ? "#6F1E1E" : "#BDBDBD"
          }}
        />
      </span>
      <span className={isDark ? "text-white" : "text-deep"}>Comparison mode</span>
    </button>
  );
}
