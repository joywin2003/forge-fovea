import type { ReactNode } from "react";

/** One surface for every "nothing here yet" case: empty chat, admin-only
 *  routes, unwired benchmarks. */
export default function EmptyState({
  title,
  body,
  children,
}: {
  title: string;
  body: string;
  children?: ReactNode;
}) {
  return (
    <div className="card-surface px-6 py-10 text-center">
      <p className="meta">{title}</p>
      <p className="mx-auto mt-3 max-w-[32rem] text-sm text-muted-foreground">{body}</p>
      {children ? <div className="mt-6">{children}</div> : null}
    </div>
  );
}
