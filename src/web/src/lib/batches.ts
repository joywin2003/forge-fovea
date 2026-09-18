/** Grouping past runs back into the batches they were measured in.
 *
 *  One POST to `/benchmarks/run` produces one run per requested mode, measured
 *  back to back on the same probes. The API returns them as a flat newest-first
 *  list with no batch id, so the grouping is reconstructed here: walk the list in
 *  order and close the current batch as soon as a mode repeats or the
 *  configuration changes.
 *
 *  Why bother: only runs that share a probe source and a k can honestly share an
 *  axis. The `esci` probes are each product's own catalog text, so recall
 *  saturates near 1.0; the `generated` ones are what a shopper would actually
 *  type. Charting both against one recall axis would show a difference in task
 *  difficulty as though it were one mode beating another.
 */

import { MODE_ORDER } from "./modes";
import type { BenchmarkRun } from "./types";

/** Newest batch first, each batch's runs in fixed mode order so a mode never
 *  moves between columns from one render to the next. */
export function comparableBatches(runs: BenchmarkRun[]): BenchmarkRun[][] {
  const batches: BenchmarkRun[][] = [];
  let current: BenchmarkRun[] = [];
  let seen = new Set<string>();

  const close = () => {
    if (current.length > 0) batches.push(sortByMode(current));
    current = [];
    seen = new Set<string>();
  };

  for (const run of runs) {
    const head = current[0];
    const breaks =
      head !== undefined &&
      (run.probe_source !== head.probe_source || run.k !== head.k || seen.has(run.mode));
    if (breaks) close();
    current.push(run);
    seen.add(run.mode);
  }
  close();

  return batches;
}

function sortByMode(runs: BenchmarkRun[]): BenchmarkRun[] {
  return [...runs].sort(
    (left, right) => MODE_ORDER.indexOf(left.mode) - MODE_ORDER.indexOf(right.mode)
  );
}

/** When the batch finished — the latest of its runs, since they ran serially. */
export function batchFinishedAt(batch: BenchmarkRun[]): string {
  return batch.reduce(
    (latest, run) => (run.finished_at > latest ? run.finished_at : latest),
    batch[0].finished_at
  );
}
