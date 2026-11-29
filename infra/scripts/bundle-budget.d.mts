/** Types of bundle-budget.mjs (tests of apps import it). */
export interface Chunk {
  path: string;
  raw: number;
  gzip: number;
  initial: boolean;
}
export interface Measure {
  chunks: Chunk[];
  initial: { files: string[]; raw: number; gzip: number };
  total: { raw: number; gzip: number };
}
export function staticImports(code: string, fromPath: string): string[];
export function htmlEntries(html: string): string[];
export function measure(dist: string): Measure;
export function check(m: Measure, budget: { initialGzipKb: number; chunkGzipKb?: number }): string[];
