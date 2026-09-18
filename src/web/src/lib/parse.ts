import type { Product } from "./types";

/** Client-side parsing so the preview can show real rows before anything is
 *  posted. Fine for demo files, wrong for a million rows — real ingest should
 *  switch to a streamed multipart upload parsed server-side. */

export type ParseResult = { rows: Product[]; skipped: number; error: string | null };

const EMPTY: ParseResult = { rows: [], skipped: 0, error: null };

export function parseDocuments(text: string): ParseResult {
  const trimmed = text.trim();
  if (!trimmed) return EMPTY;
  return trimmed.startsWith("[") || trimmed.startsWith("{")
    ? parseJson(trimmed)
    : parseCsv(trimmed);
}

function parseJson(text: string): ParseResult {
  let payload: unknown;
  try {
    payload = JSON.parse(text);
  } catch {
    return { ...EMPTY, error: "not valid JSON" };
  }

  // Accept a bare array or the `{ documents: [...] }` envelope the API takes.
  const list = Array.isArray(payload)
    ? payload
    : Array.isArray((payload as { documents?: unknown }).documents)
      ? (payload as { documents: unknown[] }).documents
      : null;

  if (!list) return { ...EMPTY, error: "expected an array of documents" };
  return collect(list.map(toProduct));
}

function parseCsv(text: string): ParseResult {
  const lines = text.split(/\r?\n/).filter((line) => line.trim().length > 0);
  const header = splitCsvLine(lines[0]).map((cell) => cell.trim().toLowerCase());

  const missing = ["product_id", "title", "description"].filter((key) => !header.includes(key));
  if (missing.length > 0) {
    return { ...EMPTY, error: `CSV is missing column(s): ${missing.join(", ")}` };
  }

  return collect(
    lines.slice(1).map((line) => {
      const cells = splitCsvLine(line);
      return toProduct({
        product_id: cells[header.indexOf("product_id")],
        title: cells[header.indexOf("title")],
        description: cells[header.indexOf("description")],
      });
    })
  );
}

/** Minimal RFC4180: commas inside double quotes, "" as an escaped quote. */
function splitCsvLine(line: string): string[] {
  const cells: string[] = [];
  let cell = "";
  let quoted = false;

  for (let index = 0; index < line.length; index += 1) {
    const char = line[index];
    if (quoted) {
      if (char === '"' && line[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else if (char === '"') {
        quoted = false;
      } else {
        cell += char;
      }
    } else if (char === '"') {
      quoted = true;
    } else if (char === ",") {
      cells.push(cell);
      cell = "";
    } else {
      cell += char;
    }
  }
  cells.push(cell);
  return cells;
}

function toProduct(row: unknown): Product | null {
  if (typeof row !== "object" || row === null) return null;
  const { product_id, title, description } = row as Record<string, unknown>;
  if (typeof product_id !== "string" || typeof title !== "string") return null;
  if (!product_id.trim() || !title.trim()) return null;
  return {
    product_id: product_id.trim(),
    title: title.trim(),
    description: typeof description === "string" ? description.trim() : "",
  };
}

/** A row without an id or a title cannot be indexed, so it is dropped here and
 *  counted rather than posted and failed server-side. */
function collect(parsed: (Product | null)[]): ParseResult {
  const rows = parsed.filter((row): row is Product => row !== null);
  const skipped = parsed.length - rows.length;
  if (rows.length === 0) {
    return { rows: [], skipped, error: "no rows with both product_id and title" };
  }
  return { rows, skipped, error: null };
}
