import type {
  CourseTree,
  CourseTreeLevel,
  LessonCard,
  LessonPart,
  LessonPartMinutes,
  LessonSession,
  LessonStatus,
  LessonStep,
  LevelCheckResult,
  LessonSummary,
  SessionStage,
  StepItem,
  WordSetProgress,
  WordSetWordStatus,
} from "@tilhero/contracts/bff";
import type { Band, WordSetCategory, WordSetIcon } from "@tilhero/contracts/content";

/**
 * Pure logic of sprint 9 in the Mini App (bff.ts «Спринт 9 · поток C / D»): the parts of a short lesson, the practice
 * items (correctness at once, the easy mode, «Соедините пары» tap-tap), «Слишком сложно» and «Как вам урок?», the
 * «Все уроки» tree with the statuses and the working level, «Проверить уровень», the word sets. Never imported by the
 * shell (App.tsx): it lives in the chunks of the lessons and the dictionary.
 */

/* ---------------------------------------------------------------- parts of a short lesson */

export const PARTS: readonly LessonPart[] = ["words", "phrases", "dialogue"];

/** The part a step belongs to: retrieval and the words — «Слова», the phrases — «Фразы», the rest — «Диалог и проверка». */
export function partOfStage(stage: SessionStage | null | undefined): LessonPart {
  if (stage === "phrases") return "phrases";
  if (stage === "words" || stage === "retrieval") return "words";
  return "dialogue";
}

/** The header of a short lesson: the part on screen, its number, the strip of the three parts. */
export function partHeader(session: Pick<LessonSession, "format" | "part"> | null, step: Pick<LessonStep, "type" | "stage"> | null): { part: LessonPart; index: number; total: number; strip: Array<"done" | "current" | "pending"> } | null {
  if (!session || session.format !== "micro") return null;
  const part = step ? (step.type === "part_done" ? (step as Extract<LessonStep, { type: "part_done" }>).part : partOfStage(step.stage)) : (session.part?.code ?? "words");
  const total = Math.max(1, session.part?.total ?? PARTS.length);
  const index = Math.min(total, PARTS.indexOf(part) + 1);
  const finished = step?.type === "part_done" || step?.type === "done";
  return { part, index, total, strip: PARTS.slice(0, total).map((_, i) => (i + 1 < index || (i + 1 === index && finished) ? "done" : i + 1 === index ? "current" : "pending")) };
}

/** Minutes of a lesson from its parts (the cards of lists); no parts — the duration of the card. */
export function partsMinutes(parts: readonly LessonPartMinutes[] | null | undefined, fallback: number): number {
  if (!parts?.length) return fallback;
  return parts.reduce((s, p) => s + Math.max(0, p.minutes), 0);
}

/** The ids of the lessons of a list (≤ 50 for one request of the parts). */
export function cardIds(cards: ReadonlyArray<Pick<LessonCard, "lesson_id"> | null | undefined>): string[] {
  const out: string[] = [];
  for (const c of cards) if (c && !out.includes(c.lesson_id)) out.push(c.lesson_id);
  return out.slice(0, 50);
}

/* ---------------------------------------------------------------- practice items */

export type PracticeKind = "choice" | "listen" | "pairs" | "assemble" | "gapChoice";

/** How a practice item of a short lesson is answered (other items — domain/lessons itemKind). */
export function practiceKind(item: Pick<StepItem, "item_type" | "options">): PracticeKind | null {
  switch (item.item_type) {
    case "meaning_choice":
    case "en_choice":
    // sprint 10 (Chinese): reading a character (pinyin options), the characters by the translation
    case "pinyin_choice":
    case "hanzi_choice":
      return "choice";
    case "listen_choice":
    // sprint 10: the tone by ear — the word plays, the options are pinyin with different tones
    case "tone_choice":
      return "listen";
    case "match_pairs":
      return "pairs";
    case "assemble":
      return "assemble";
    default:
      return null;
  }
}

/** «Соедините пары»: a word picked on either side (tap), then its match on the other side closes the pair (F9-8: the
 *  translations are not locked until a word is picked); a pair is undone by a tap on either side. */
export interface PairsState {
  /** the left word waiting for its translation */
  pick: number | null;
  /** the translation waiting for its word (picked first on the right) */
  pickR: number | null;
  /** [left, right] in the order they were made */
  pairs: Array<[number, number]>;
}
export const pairsStart = (): PairsState => ({ pick: null, pickR: null, pairs: [] });

export const pairOfLeft = (s: PairsState, l: number): [number, number] | undefined => s.pairs.find((p) => p[0] === l);
export const pairOfRight = (s: PairsState, r: number): [number, number] | undefined => s.pairs.find((p) => p[1] === r);

/** A tap on a column: on a word of a pair — undo the pair; with a word picked on the other side — close the pair;
 *  otherwise — pick this word (a second tap unpicks it). */
export function pairsTap(s: PairsState, side: "left" | "right", i: number): PairsState {
  const pickR = s.pickR ?? null;
  if (side === "left") {
    if (pairOfLeft(s, i)) return { pick: null, pickR, pairs: s.pairs.filter((p) => p[0] !== i) };
    if (pickR !== null) return { pick: null, pickR: null, pairs: [...s.pairs, [i, pickR]] };
    return { pick: s.pick === i ? null : i, pickR, pairs: s.pairs };
  }
  if (pairOfRight(s, i)) return { pick: s.pick, pickR: null, pairs: s.pairs.filter((p) => p[1] !== i) };
  if (s.pick !== null) return { pick: null, pickR: null, pairs: [...s.pairs, [s.pick, i]] };
  return { pick: s.pick, pickR: pickR === i ? null : i, pairs: s.pairs };
}

/** All pairs made: the answer {pairs} (left → right), sorted by the left index. */
export function pairsAnswer(s: PairsState, n: number): { pairs: Array<[number, number]> } | null {
  if (n <= 0 || s.pairs.length !== n) return null;
  return { pairs: [...s.pairs].sort((a, b) => a[0] - b[0]).map(([l, r]) => [l, r]) };
}

/** The right pairs of a wrong answer («en — перевод; …», StepResult.feedback.correct_answer) → the wrong left indices
 *  and the right translation of each. */
export function pairsCorrection(correct: string | null, left: readonly string[]): Map<number, string> {
  const out = new Map<number, string>();
  if (!correct) return out;
  for (const part of correct.split(/;\s*/)) {
    const at = part.indexOf(" — ");
    if (at < 0) continue;
    const en = part.slice(0, at).trim();
    const i = left.findIndex((x) => x.trim().toLowerCase() === en.toLowerCase());
    if (i >= 0 && !out.has(i)) out.set(i, part.slice(at + 3).trim());
  }
  return out;
}

/**
 * The options of a checked choice (sprint 9, F9-1): the right one — «right», the chosen wrong one — «wrong», the others —
 * nothing. The right option is found by its text (StepResult.feedback.correct_answer — the text of the right option;
 * case and spaces aside); a right answer marks the chosen option. «Не знаю» (nothing chosen) marks only the right one.
 */
export function optionVerdicts(
  options: readonly string[],
  chosen: number | null,
  feedback: { correct: boolean; correct_answer: string | null } | null,
): Array<"right" | "wrong" | null> {
  const out: Array<"right" | "wrong" | null> = options.map(() => null);
  if (!feedback) return out;
  const pick = chosen !== null && chosen >= 0 && chosen < options.length ? chosen : null;
  if (feedback.correct) {
    if (pick !== null) out[pick] = "right";
    return out;
  }
  const norm = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();
  const right = feedback.correct_answer ? options.findIndex((o) => norm(o) === norm(feedback.correct_answer!)) : -1;
  if (right >= 0) out[right] = "right";
  if (pick !== null && pick !== right) out[pick] = "wrong";
  return out;
}

/* ---------------------------------------------------------------- «Слишком сложно», «Как вам урок?» */

export const BAND_ORDER: readonly Band[] = ["A0", "A1", "A2", "B1", "B2"];
export const lowerBand = (b: Band): Band => BAND_ORDER[Math.max(0, BAND_ORDER.indexOf(b) - 1)]!;

/** «Слишком сложно» is offered in a lesson (not in a check, a duel, a scenario) while it goes on. */
export function canSayTooHard(s: Pick<LessonSession, "kind" | "status"> | null): boolean {
  return !!s && s.kind === "lesson" && ["ready", "in_progress", "paused"].includes(s.status);
}

/** «Как вам урок?» — only a finished lesson (not a review, a scenario, a reading). */
export function canRate(s: Pick<LessonSummary, "kind" | "status"> | null): boolean {
  return !!s && s.kind === "lesson" && s.status === "completed";
}

/** The rating given on this device (the server keeps the real one; repeats with another rating are 409). */
const RATED_KEY = "tilhero.rated";
export const ratings = {
  get(sessionId: string): string | null {
    try {
      return (JSON.parse(window.sessionStorage?.getItem(RATED_KEY) ?? "{}") as Record<string, string>)[sessionId] ?? null;
    } catch {
      return null;
    }
  },
  set(sessionId: string, rating: string): void {
    try {
      const m = JSON.parse(window.sessionStorage?.getItem(RATED_KEY) ?? "{}") as Record<string, string>;
      m[sessionId] = rating;
      window.sessionStorage?.setItem(RATED_KEY, JSON.stringify(m));
    } catch {
      /* storage unavailable */
    }
  },
};

/** The result of a session: a level check or a lesson summary. */
export function isLevelResult(x: LessonSummary | LevelCheckResult): x is LevelCheckResult {
  return "band" in x && !("kind" in x);
}

/* ---------------------------------------------------------------- «Все уроки», the working level */

/** Status → the tone of its pill (a status is always a word, never a colour alone). */
export const STATUS_TONE: Record<LessonStatus, "ok" | "warn" | "mute" | undefined> = { passed: "ok", next: undefined, repeat: "warn", in_plan: undefined, covered: "mute", new: "mute" };

/** The levels where the learner may set the working level (the bands of the course tree). */
export function levelChoices(t: Pick<CourseTree, "levels"> | null): Band[] {
  return t ? t.levels.map((l) => l.band) : [];
}

/** «Проверить уровень» for a level: not for a level already counted; when the attempt was less than a day ago — the time;
 *  not offered at all without a time (the last level of the learner's audience: learning-plan, available false). */
export type CheckState = { kind: "hidden" } | { kind: "available" } | { kind: "wait"; at: string };
export function levelCheckState(l: Pick<CourseTreeLevel, "covered" | "level_check">): CheckState {
  if (l.covered) return { kind: "hidden" };
  if (l.level_check.available) return { kind: "available" };
  return l.level_check.next_attempt_at ? { kind: "wait", at: l.level_check.next_attempt_at } : { kind: "hidden" };
}

/** «8 из 10» — a level is counted at 80 % (lessons decides; the client only explains). */
export const LEVEL_PASS_PCT = 80;
export function levelCheckPct(r: Pick<LevelCheckResult, "correct" | "total">): number {
  return r.total > 0 ? Math.round((r.correct / r.total) * 100) : 0;
}

/* ---------------------------------------------------------------- word sets */

/** The icon of a set (WordSetIcon — the fixed list of the content): a picture the Mini App draws itself. */
export const SET_ICON: Record<WordSetIcon, string> = {
  verb: "🏃",
  irregular: "🔁",
  adjective: "✨",
  preposition: "📍",
  adverb: "⏱️",
  pronoun: "👤",
  numbers: "🔢",
  colors: "🎨",
  family: "👪",
  body: "🖐️",
  clothes: "👕",
  food: "🍎",
  house: "🏠",
  weather: "⛅",
  time: "🕒",
  feelings: "🙂",
  city: "🏙️",
  work: "💼",
  sport: "⚽",
  travel: "✈️",
  health: "🩺",
  shopping: "🛒",
  school: "🎒",
};

/** Sets of a category and a level (null — every level), in the order of the catalog. */
export function filterSets(items: readonly WordSetProgress[], category: WordSetCategory, level: Band | null): WordSetProgress[] {
  return items.filter((s) => s.category === category && (!level || s.level === level));
}

/** Levels present among the sets of a category (for the level chips). */
export function setLevels(items: readonly WordSetProgress[], category: WordSetCategory): Band[] {
  return BAND_ORDER.filter((b) => items.some((s) => s.category === category && s.level === b));
}

/** Progress of a set: «known» (learned or «Знаю это») of the total, and the words in the dictionary. */
export function setProgress(s: Pick<WordSetProgress, "total" | "known" | "learning" | "due" | "new">): { pct: number; inDictionary: number } {
  const total = Math.max(0, s.total);
  return { pct: total ? Math.round((Math.max(0, s.known) / total) * 100) : 0, inDictionary: total - Math.max(0, s.new) };
}

/** «Знаю это» is offered for a word not marked known yet. */
export const canMarkKnown = (status: WordSetWordStatus): boolean => status !== "known";
