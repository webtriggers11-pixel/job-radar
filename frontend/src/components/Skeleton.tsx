// Placeholder shapes while a page loads (UI.md 11).
export function CardSkeleton() {
  return (
    <div className="card space-y-3" aria-hidden>
      <div className="skeleton h-6 w-32" />
      <div className="skeleton h-5 w-3/4" />
      <div className="flex gap-2">
        <div className="skeleton h-5 w-20" />
        <div className="skeleton h-5 w-24" />
        <div className="skeleton h-5 w-16" />
      </div>
      <div className="skeleton h-16 w-full" />
    </div>
  );
}

export function PageSkeleton({ cards = 3 }: { cards?: number }) {
  return (
    <div className="space-y-4" role="status" aria-label="Loading">
      <div className="skeleton h-7 w-48" />
      {Array.from({ length: cards }, (_, i) => (
        <CardSkeleton key={i} />
      ))}
    </div>
  );
}
