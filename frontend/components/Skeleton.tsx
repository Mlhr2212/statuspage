export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="card divide-y divide-zinc-100" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-4">
          <div className="h-4 w-40 animate-pulse rounded bg-zinc-200" />
          <div className="h-5 w-24 animate-pulse rounded-full bg-zinc-100" />
          <div className="ml-auto h-4 w-16 animate-pulse rounded bg-zinc-100" />
        </div>
      ))}
    </div>
  );
}
