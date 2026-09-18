import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import Reveal from "./Reveal";

/** Page column. Chat keeps the portfolio's width; admin passes a wider one
 *  because it holds tables. */
export function Container({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("mx-auto w-full max-w-[46rem] px-6", className)}>{children}</div>;
}

/** The portfolio's section header, kept exactly: mono tabular index, .meta
 *  title, hairline taking the rest of the row. The portfolio wraps this in its
 *  own Container; here the page owns its column, so this is the header only. */
export default function Section({
  index,
  title,
  children,
  className,
}: {
  index: string;
  title: string;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("py-8", className)}>
      <Reveal>
        <h2 className="mb-6 flex items-center gap-4">
          <span className="font-mono text-[11px] tabular-nums text-accent">{index}</span>
          <span className="meta text-muted-foreground">{title}</span>
          <span aria-hidden className="h-px flex-1 bg-line" />
        </h2>
      </Reveal>
      {children}
    </section>
  );
}
