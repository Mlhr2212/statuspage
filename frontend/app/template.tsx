export default function Template({ children }: { children: React.ReactNode }) {
  // Re-mounts per navigation → a consistent, subtle enter transition for
  // every route without per-page code. Disabled via prefers-reduced-motion.
  return <div className="anim-in">{children}</div>;
}
