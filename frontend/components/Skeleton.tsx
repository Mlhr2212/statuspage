export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="card divide-y divide-zinc-100" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-4">
          <div className="shimmer h-4 w-40 rounded" />
          <div className="shimmer h-5 w-24 rounded-full" />
          <div className="shimmer ml-auto h-4 w-16 rounded" />
        </div>
      ))}
    </div>
  );
}
