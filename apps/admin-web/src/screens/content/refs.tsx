/**
 * Reference lists of the content section (rows of courses, modules, skills, lessons, rubrics, scenarios, media): the
 * selects of the editors (primary skill, rubric, scenario, linked asset) and the course tree. Loaded once per visit of
 * the section, refreshed after a command; a failed kind just leaves its select with the ids already in the payload.
 *
 * Sprint 10: the language pairs (target language of a pair, its audiences) and the pair of a course (the `pair_id` of
 * the course's latest version, as the catalog resolves it — INTERNAL_API §1.3) give the target language of a payload:
 * `useTargetLang(kind, payload)` — course and scenario by their own `pair_id`, lesson / word set / skill / module by the
 * pair of their course. Unknown (not loaded yet, no course) — English, as the catalog for a pair it does not know.
 * Sprint 11: the target `uz` and the content locales of the pair (`ui_locales`, К5: ru-uz — RU only) —
 * `useContentLocales(kind, payload)`; a pair outside the reference — by its code (ru-uz → uz, RU only), as the catalog.
 * Rubrics, media and readings are not of one pair: RU and UZ. `useCourseWordForms` — the forms of the words of the sets
 * of an Uzbek course (the latest versions, as the catalog's RefContext.word_forms) for the key words of its lessons.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ContentRow, PairCard } from "@tilhero/contracts/admin";
import type { ContentKind } from "@tilhero/contracts/content";
import type { UiLang } from "@tilhero/contracts/admin";
import { Content, Languages } from "../../api/endpoints";
import { uzKey } from "@tilhero/contracts/uz";
import type { WordSetPayload } from "@tilhero/contracts/content";
import { pairLocales, pairTarget, type WordForms } from "./model";
import type { TargetLang } from "./text";
import { LOCALES_ALL } from "./uz";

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
  /** sprint 11: the content locales of a pair (`ui_locales` of the reference; unknown pair — by its code: ru-uz → RU) */
  localesOf(pairId: string | null | undefined): readonly UiLang[];
  /** the pair of a course (its latest version); undefined — not known yet (`askCourse` asks for it) */
  coursePair(courseId: string | null | undefined): string | null | undefined;
  askCourse(courseId: string): void;
}

const RefsCtx = createContext<Refs>({ rows: {}, loaded: false, reload: async () => undefined, options: () => [], title: (_k, key) => key ?? "", pairs: null, targetOf: pairTarget, localesOf: pairLocales, coursePair: () => null, askCourse: () => undefined });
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
        return p ? (p.target === "zh" || p.target === "uz" ? p.target : "en") : pairTarget(pairId);
      },
      localesOf: (pairId) => {
        if (!pairId) return LOCALES_ALL;
        const p = pairs?.find((x) => x.pair_id === pairId);
        if (!p) return pairLocales(pairId);
        // the order of the reference is RU, UZ (as the catalog); an empty list — RU, as for a pair it does not know
        const xs = LOCALES_ALL.filter((l) => p.ui_locales.includes(l));
        return xs.length ? xs : pairLocales(pairId);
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
  return useContentPair(kind, payload).target;
}

/**
 * Sprint 11: the pair of a payload with its target language and content locales — course and scenario by their own
 * pair, lesson / word set / skill / module by the pair of their course; rubrics, media, readings — no pair (RU and UZ).
 */
export function useContentPair(kind: ContentKind, payload: unknown): { pair: string | null; target: TargetLang; locales: readonly UiLang[] } {
  const refs = useRefs();
  const p = (payload ?? {}) as { pair_id?: string | null; course_id?: string };
  const byCourse = kind === "lesson" || kind === "word_set" || kind === "skill" || kind === "module";
  const courseId = byCourse && typeof p.course_id === "string" ? p.course_id : null;
  const coursePair = courseId ? refs.coursePair(courseId) : null;
  const { askCourse } = refs;
  useEffect(() => {
    if (courseId && coursePair === undefined) askCourse(courseId);
  }, [courseId, coursePair, askCourse]);
  const pair = kind === "course" || kind === "scenario" ? (p.pair_id ?? "ru-en") : byCourse ? (coursePair ?? null) : null;
  return { pair, target: pair ? refs.targetOf(pair) : "en", locales: pair ? refs.localesOf(pair) : LOCALES_ALL };
}

/** Sprint 11: the content locales of a payload (`ui_locales` of its pair; К5: ru-uz — RU only). */
export function useContentLocales(kind: ContentKind, payload: unknown): readonly UiLang[] {
  return useContentPair(kind, payload).locales;
}

/* ---------------------------------------------------------------- sprint 11: forms of the words of a course */

/** course → (uzKey(word) → forms) of the latest versions of its word sets; a key present = loaded (or loading) */
const FORMS = new Map<string, Promise<Map<string, string[]>>>();

async function loadCourseForms(courseId: string): Promise<Map<string, string[]>> {
  const rows = await allRows("word_set");
  const out = new Map<string, string[]>();
  const queue = [...rows];
  // ≤ 4 requests at a time (as the meta of «Наборы слов»); a set that cannot be read — no forms from it
  await Promise.all(
    Array.from({ length: 4 }, async () => {
      for (let r = queue.shift(); r; r = queue.shift()) {
        const v = await Content.version("word_set", r.key, r.latest_version).catch(() => null);
        const p = v?.payload as Partial<WordSetPayload> | undefined;
        if (!p || p.course_id !== courseId || !Array.isArray(p.words)) continue;
        for (const w of p.words) {
          if (typeof w?.en !== "string" || !Array.isArray(w.forms)) continue;
          const k = uzKey(w.en);
          const xs = out.get(k) ?? [];
          for (const f of w.forms) if (typeof f === "string" && !xs.includes(f)) xs.push(f);
          out.set(k, xs);
        }
      }
    }),
  );
  return out;
}

/** Forget the loaded forms (a word set was saved): the next lesson of the course loads them again. */
export function forgetCourseForms(): void {
  FORMS.clear();
}

/**
 * Sprint 11: the forms of the words of the word sets of a course (catalog RefContext.word_forms) — for the key words of
 * an Uzbek lesson (`enabled`); null while loading, then a function by the word (uzKey). Not enabled — undefined.
 */
export function useCourseWordForms(courseId: string | null | undefined, enabled: boolean): WordForms | undefined {
  const [state, setState] = useState<{ course: string; forms: Map<string, string[]> } | null>(null);
  useEffect(() => {
    if (!enabled || !courseId) return;
    let live = true;
    let p = FORMS.get(courseId);
    if (!p) {
      p = loadCourseForms(courseId);
      p.catch(() => FORMS.delete(courseId));
      FORMS.set(courseId, p);
    }
    p.then(
      (forms) => live && setState({ course: courseId, forms }),
      () => live && setState({ course: courseId, forms: new Map() }),
    );
    return () => {
      live = false;
    };
  }, [courseId, enabled]);
  return useMemo(() => {
    if (!enabled || !courseId) return undefined;
    if (!state || state.course !== courseId) return null;
    const forms = state.forms;
    return (word: string) => forms.get(uzKey(word)) ?? [];
  }, [enabled, courseId, state]);
}
