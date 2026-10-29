"use client";

import { useMemo } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { LatencyPoint } from "@/lib/types";
import { fmtMs, shortDateTime } from "@/lib/format";

function tickFormat(iso: string, range: string): string {
  const d = new Date(iso);
  if (range === "24h") {
    return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" }).format(d);
  }
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }).format(d);
}

export default function LatencyChart({ points, range }: { points: LatencyPoint[]; range: string }) {
  const data = useMemo(
    () =>
      points.map((p) => ({
        ts: p.ts,
        latency: p.latency_ms,
        successRate: p.success_rate,
      })),
    [points],
  );

  if (data.length === 0) {
    return (
      <div className="flex h-56 items-center justify-center rounded-md bg-zinc-50 text-sm text-zinc-400">
        No checks recorded in this window yet
      </div>
    );
  }

  return (
    <div className="h-56 w-full" role="img" aria-label="Latency chart">
      <ResponsiveContainer>
        <AreaChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
          <XAxis
            dataKey="ts"
            tickFormatter={(v) => tickFormat(v, range)}
            tick={{ fontSize: 11, fill: "#71717a" }}
            tickLine={false}
            axisLine={{ stroke: "#e4e4e7" }}
            minTickGap={40}
          />
          <YAxis
            tick={{ fontSize: 11, fill: "#71717a" }}
            tickLine={false}
            axisLine={false}
            tickFormatter={(v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${v}ms`)}
            width={56}
          />
          <Tooltip
            contentStyle={{ fontSize: 12, borderRadius: 8, border: "1px solid #e4e4e7" }}
            labelFormatter={(v) => shortDateTime(String(v))}
            formatter={(value, name) =>
              name === "latency"
                ? [value === null ? "no data" : fmtMs(typeof value === "number" ? value : null), "check latency"]
                : [String(value), name]
            }
          />
          <Area
            type="monotone"
            dataKey="latency"
            stroke="#18181b"
            strokeWidth={1.5}
            fill="#18181b"
            fillOpacity={0.06}
            connectNulls={false}
            dot={false}
            isAnimationActive={true}
            animationDuration={350}
            animationEasing="ease-out"
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
