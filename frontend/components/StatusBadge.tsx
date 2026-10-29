import { AlertTriangle, CheckCircle2, Clock, HelpCircle, PauseCircle } from "lucide-react";
import clsx from "clsx";
import type { DisplayState } from "@/lib/types";

const CONFIG: Record<
  string,
  { label: string; icon: typeof CheckCircle2; classes: string }
> = {
  up: {
    label: "Operational",
    icon: CheckCircle2,
    classes: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  },
  down: {
    label: "Down",
    icon: AlertTriangle,
    classes: "bg-red-50 text-red-700 ring-red-600/20",
  },
  paused: {
    label: "Paused",
    icon: PauseCircle,
    classes: "bg-amber-50 text-amber-700 ring-amber-600/25",
  },
  pending: {
    label: "Pending",
    icon: Clock,
    classes: "bg-zinc-100 text-zinc-600 ring-zinc-500/20",
  },
  unknown: {
    label: "Unknown",
    icon: HelpCircle,
    classes: "bg-zinc-100 text-zinc-500 ring-zinc-500/20",
  },
};

export default function StatusBadge({
  state,
  stale,
  size = "md",
}: {
  state: DisplayState;
  stale?: boolean;
  size?: "sm" | "md";
}) {
  const effective = stale && state === "up" ? "unknown" : state;
  const c = CONFIG[effective] ?? CONFIG.unknown;
  const Icon = c.icon;
  const label = effective === "unknown" && state === "up" ? "Stale" : c.label;
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1.5 rounded-full font-medium ring-1 ring-inset transition-colors duration-150",
        size === "sm" ? "px-2 py-0.5 text-xs" : "px-2.5 py-1 text-sm",
        c.classes,
      )}
    >
      {effective === "down" ? (
        <span className="pulse-dot flex h-1.5 w-1.5 rounded-full bg-red-500 text-red-500" aria-hidden />
      ) : (
        <Icon className={size === "sm" ? "h-3 w-3" : "h-3.5 w-3.5"} aria-hidden />
      )}
      {label}
    </span>
  );
}
