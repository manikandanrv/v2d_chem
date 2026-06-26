/**
 * Phase 3m — minimal SVG sparkline for KPI cards.
 *
 * No d3 dependency: cards already lean on tabular numbers, the
 * sparkline is a 60×24 px visual cue for trend direction. We compute
 * the polyline ourselves and add a soft area-fill for legibility on
 * the white card background.
 */

interface Props {
  values: number[];
  width?: number;
  height?: number;
  stroke?: string;
  /** When true, higher = worse (defects). Inverts the "good direction" tint. */
  invertGood?: boolean;
}

export function Sparkline({ values, width = 110, height = 28, stroke, invertGood }: Props) {
  if (values.length === 0) {
    return (
      <svg width={width} height={height}>
        <line
          x1="0"
          y1={height / 2}
          x2={width}
          y2={height / 2}
          stroke="#cbd5e1"
          strokeDasharray="3 3"
        />
      </svg>
    );
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const stepX = values.length > 1 ? width / (values.length - 1) : width;
  const points = values.map((v, i) => {
    const x = i * stepX;
    const y = height - ((v - min) / range) * (height - 4) - 2;
    return [x, y] as const;
  });
  const pathD =
    "M " + points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" L ");
  const fillD = pathD + ` L ${width.toFixed(1)},${height} L 0,${height} Z`;

  // Direction tint: last vs. first. If invertGood, reverse the colour mapping.
  const delta = values[values.length - 1] - values[0];
  const goodWhenUp = !invertGood;
  const trendColor =
    delta === 0
      ? "#94a3b8"
      : (delta > 0) === goodWhenUp
      ? "#10b981"
      : "#ef4444";
  const lineStroke = stroke ?? trendColor;

  return (
    <svg width={width} height={height} role="img" aria-label="trend">
      <path d={fillD} fill={lineStroke} fillOpacity={0.12} />
      <path d={pathD} fill="none" stroke={lineStroke} strokeWidth={1.5} strokeLinejoin="round" />
      <circle
        cx={points[points.length - 1][0]}
        cy={points[points.length - 1][1]}
        r={2}
        fill={lineStroke}
      />
    </svg>
  );
}
