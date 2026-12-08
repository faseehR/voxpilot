import { prettyKey } from "@/lib/api";

export function StateValue({ v }: { v: unknown }) {
  if (v == null || v === "") return <span className="text-mute/50">—</span>;
  if (Array.isArray(v))
    return v.length ? (
      <span className="flex flex-wrap gap-1">
        {v.map((x, i) => (
          <span key={i} className="rounded-md bg-white/5 px-1.5 py-0.5 text-xs">
            {typeof x === "object" ? JSON.stringify(x) : String(x)}
          </span>
        ))}
      </span>
    ) : (
      <span className="text-mute/50">—</span>
    );
  if (typeof v === "object")
    return (
      <span className="grid gap-0.5">
        {Object.entries(v as Record<string, unknown>).map(([k, x]) => (
          <span key={k} className="text-xs">
            <span className="text-mute">{prettyKey(k)}:</span> {x == null ? "—" : String(x)}
          </span>
        ))}
      </span>
    );
  return <span>{String(v)}</span>;
}

export function StateGrid({ state, fields }: { state: Record<string, unknown>; fields?: string[] }) {
  const keys = fields?.length ? Array.from(new Set([...fields, ...Object.keys(state)])) : Object.keys(state);
  if (!keys.length) return <p className="text-sm text-mute">State appears after the first exchange.</p>;
  return (
    <dl className="grid gap-3">
      {keys.map((k) => (
        <div key={k} className="grid grid-cols-[110px_1fr] gap-3 text-sm">
          <dt className="pt-0.5 font-mono text-[11px] uppercase tracking-wide text-mute">{prettyKey(k)}</dt>
          <dd className="min-w-0 break-words">
            <StateValue v={state[k]} />
          </dd>
        </div>
      ))}
    </dl>
  );
}
