import Reveal from "./Reveal";

export type Stat = { label: string; value: string };

/** Mono tabular figures so the row does not shuffle as numbers change. */
export default function StatRow({ stats }: { stats: Stat[] }) {
  return (
    <Reveal>
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {stats.map(({ label, value }) => (
          <div key={label} className="card-lift px-4 py-3">
            <dt className="meta">{label}</dt>
            <dd className="mt-1.5 font-mono text-sm tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </Reveal>
  );
}
