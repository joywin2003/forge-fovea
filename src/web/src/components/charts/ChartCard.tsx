"use client";

import { useId, useState } from "react";
import type { ReactNode } from "react";

/** The frame every chart on this page sits in.
 *
 *  It exists to make the table view non-optional. The palette here is the app's
 *  own achromatic one, so the recessive track colour sits at 1.25:1 against the
 *  card — fine for a gridline, far below the 3:1 a data-bearing mark needs. The
 *  relief for that is direct labels plus a table twin, so the toggle is built
 *  into the frame rather than left to each caller to remember.
 */
export default function ChartCard({
  title,
  hint,
  unit,
  columns,
  rows,
  children,
}: {
  title: string;
  hint?: string;
  /** Shown beside the title, so values on the marks need no repeated suffix. */
  unit?: string;
  /** Header cells for the table twin. */
  columns: string[];
  /** Body rows for the table twin, already formatted for display. */
  rows: string[][];
  children: ReactNode;
}) {
  const [table, setTable] = useState(false);
  const id = useId();

  return (
    <figure className="card-surface flex flex-col px-4 py-4">
      <figcaption className="flex items-baseline justify-between gap-3">
        <div className="min-w-0">
          <h3 className="meta truncate">
            {title}
            {unit && <span className="text-faint"> · {unit}</span>}
          </h3>
        </div>
        <button
          type="button"
          onClick={() => setTable((previous) => !previous)}
          aria-expanded={table}
          aria-controls={id}
          className="meta shrink-0 text-faint transition-colors hover:text-foreground"
        >
          {table ? "chart" : "table"}
        </button>
      </figcaption>

      <div id={id} className="mt-4 flex-1">
        {table ? (
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-line">
                {columns.map((column) => (
                  <th
                    key={column}
                    scope="col"
                    className="meta py-1.5 text-left font-normal first:pl-0 last:text-right"
                  >
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row[0]} className="border-b border-line/50 last:border-0">
                  {row.map((cell, index) => (
                    <td
                      key={index}
                      className={`py-1.5 font-mono tabular-nums ${
                        index === 0 ? "text-muted-foreground" : "text-foreground"
                      } ${index === row.length - 1 ? "text-right" : ""}`}
                    >
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          children
        )}
      </div>

      {hint && <p className="mt-3 text-xs leading-relaxed text-muted-foreground">{hint}</p>}
    </figure>
  );
}
