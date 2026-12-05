/**
 * Reference lists of the content section (rows of courses, modules, skills, lessons, rubrics, scenarios, media): the
 * selects of the editors (primary skill, rubric, scenario, linked asset) and the course tree. Loaded once per visit of
 * the section, refreshed after a command; a failed kind just leaves its select with the ids already in the payload.
 *
 * Sprint 10: the language pairs (target language of a pair, its audiences) and the pair of a course (the `pair_id` of
 * the course's latest version, as the catalog resolves it — INTERNAL_API §1.3) give the target language of a payload:
 * `useTargetLang(kind, payload)` — course and scenario by their own `pair_id`, lesson / word set / skill / module by the
 * pair of their course. Unknown (not loaded yet, no course) — English, as the catalog for a pair it does not know.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ContentRow, PairCard } from "@tilhero/contracts/admin";
import type { ContentKind } from "@tilhero/contracts/content";
import { Content, Languages } from "../../api/endpoints";
import { pairTarget } from "./model";
import type { TargetLang } from "./text";

export const REF_KINDS: readonly ContentKind[] = ["course", "module", "skill", "lesson", "rubric", "scenario", "media_asset", "media_exercise"];

export interface Refs {
  rows: Partial<Record<ContentKind, ContentRow[]>>;
  loaded: boolean;
  reload(kind?: ContentKind): Promise<void>;
  options(kind: ContentKind, opts?: { publishedOnly?: boolean }): Array<{ v: string; label: string }>;
  title(kind: ContentKind, key: string | null | undefined): string;
  /** sprint 10: the language pairs (null — not loaded or no access) */
  pairs: PairCard[] | null;
  /** the target language of a pair (the reference of pairs; unknown pair — by its code: ru-zh → zh) */
  targetOf(pairId: string | null | undefined): TargetLang;
  /** the pair of a course (its latest version); undefined — not known yet (`askCourse` asks for it) */
  coursePair(courseId: string | null | undefined): string | null | undefined;
  askCourse(courseId: string): void;
}

const RefsCtx = createContext<Refs>({ rows: {}, loaded: false, reload: async () => undefined, options: () => [], title: (_k, key) => key ?? "", pairs: null, targetOf: pairTarget, coursePair: () => null, askCourse: () => undefined });
export const useRefs = () => useContext(RefsCtx);

async function allRows(kind: ContentKind): Promise<ContentRow[]> {
  const out: ContentRow[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < 5; page++) {
    const r = await Content.list(kind, { cursor, limit: 100 });
    out.push(...r.items);
    cursor = r.next_cursor;
    if (!cursor) break;
  }
  return out;
}

export function RefsProvider({ children }: { children: React.ReactNode }) {
  const [rows, setRows] = useState<Partial<Record<ContentKind, ContentRow[]>>>({});
  const [loaded, setLoaded] = useState(false);
  const [pairs, setPairs] = useState<PairCard[] | null>(null);
  /** course → pair_id of its latest version (null — no such course); a key present = asked for */
  const [coursePairs, setCoursePairs] = useState<Record<string, string | null>>({});
  const asked = useRef(new Set<string>());
  const reload = useCallback(async (kind?: ContentKind) => {
    const kinds = kind ? [kind] : REF_KINDS;
    // a saved course may have another pair now: its language is asked for again
    if (!kind || kind === "course") {
      asked.current.clear();
      setCoursePairs({});
    }
    const res = await Promise.allSettled(kinds.map((k) => allRows(k)));
    setRows((prev) => {
      const next = { ...prev };
      kinds.forEach((k, i) => {
        const r = res[i]!;
        if (r.status === "fulfilled") next[k] = r.value;
      });
      return next;
    });
    setLoaded(true);
  }, []);
  useEffect(() => {
    void reload();
    Languages.pairs().then(
      (r) => setPairs(r.items),
      () => setPairs(null),
    );
  }, [reload]);
  const askCourse = useCallback(
    (courseId: string) => {
      if (!loaded || asked.current.has(courseId)) return;
      asked.current.add(courseId);
      const row = (rows.course ?? []).find((r) => r.key === courseId);
      const byPairs = () => pairs?.find((x) => x.course_id === courseId)?.pair_id ?? null;
      const done = (pair: string | null) => setCoursePairs((m) => ({ ...m, [courseId]: pair }));
      if (!row) return done(byPairs());
      Content.version("course", courseId, row.latest_version).then(
        (v) => done(typeof (v.payload as { pair_id?: unknown }).pair_id === "string" ? String((v.payload as { pair_id: string }).pair_id) : byPairs()),
        () => done(byPairs()),
      );
    },
    [rows.course, pairs, loaded],
  );
  const value = useMemo<Refs>(
    () => ({
      rows,
      loaded,
      reload,
      pairs,
      targetOf: (pairId) => {
        if (!pairId) return "en";
        const p = pairs?.find((x) => x.pair_id === pairId);
        return p ? (p.target === "zh" ? "zh" : "en") : pairTarget(pairId);
      },
      coursePair: (courseId) => (!courseId ? null : courseId in coursePairs ? coursePairs[courseId] : undefined),
      askCourse,
      options: (kind, opts) =>
        (rows[kind] ?? [])
          .filter((r) => !opts?.publishedOnly || r.published_version != null)
          .map((r) => ({ v: r.key, label: `${r.title.ru || r.key} · ${r.key}` })),
      title: (kind, key) => {
        if (!key) return "";
        const r = (rows[kind] ?? []).find((x) => x.key === key);
        return r?.title.ru || key;
      },
    }),
    [rows, loaded, reload, pairs, coursePairs, askCourse],
  );
  return <RefsCtx.Provider value={value}>{children}</RefsCtx.Provider>;
}

/** Options of a ref select with the current value kept even when it is not in the list (unknown / not loaded). */
export function withCurrent(options: Array<{ v: string; label: string }>, current: string | null | undefined, empty?: string): Array<{ v: string; label: string }> {
  const out = [...options];
  if (current && !out.some((o) => o.v === current)) out.unshift({ v: current, label: current });
  if (empty != null) out.unshift({ v: "", label: empty });
  return out;
}

/**
 * The target language of a payload (sprint 10): course and scenario — their own pair (a scenario without one — ru-en);
 * lesson, word set, skill, module — the pair of their course. English until the pair of the course is known.
 */
export function useTargetLang(kind: ContentKind, payload: unknown): TargetLang {
  const refs = useRefs();
  const p = (payload ?? {}) as { pair_id?: string | null; course_id?: string };
  const byCourse = kind === "lesson" || kind === "word_set" || kind === "skill" || kind === "module";
  const courseId = byCourse && typeof p.course_id === "string" ? p.course_id : null;
  const pair = courseId ? refs.coursePair(courseId) : null;
  const { askCourse } = refs;
  useEffect(() => {
    if (courseId && pair === undefined) askCourse(courseId);
  }, [courseId, pair, askCourse]);
  if (kind === "course" || kind === "scenario") return refs.targetOf(p.pair_id ?? "ru-en");
  return byCourse ? refs.targetOf(pair ?? null) : "en";
}
