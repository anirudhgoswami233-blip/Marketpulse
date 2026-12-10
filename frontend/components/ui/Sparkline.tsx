/** A tiny inline-SVG sparkline for table rows — no charting library, coloured up/down by net direction. */
export function Sparkline({
  values,
  width = 64,
  height = 20,
  label,
}: {
  values: number[];
  width?: number;
  height?: number;
  label?: string;
}) {
  const clean = values.filter((v) => Number.isFinite(v));
  if (clean.length < 2) return <span className="text-2xs text-muted">—</span>;

  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const span = max - min || 1;
  const pad = 2; // keep the stroke off the top/bottom edge
  const stepX = clean.length > 1 ? width / (clean.length - 1) : width;
  const points = clean
    .map((v, i) => {
      const x = i * stepX;
      const y = pad + (height - 2 * pad) * (1 - (v - min) / span);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const up = clean[clean.length - 1] >= clean[0];

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className={up ? "text-up" : "text-down"}
      role="img"
      aria-label={label ?? (up ? "trending up" : "trending down")}
      preserveAspectRatio="none"
    >
      <polyline
        points={points}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.25"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  );
}
