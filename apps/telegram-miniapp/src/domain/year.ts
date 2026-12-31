import type { BadgeView, YearOpponent, YearReview } from "@tilhero/contracts/bff";

/**
 * 31.12.2026: «Итоги года» — pure rules of the year album (no React). The year shown by the screen, the row of
 * «Профиль», the route year_review and the auto-opening at the first login; which pages a learner gets (a page whose
 * source is down — its section null — or whose count is zero is skipped; children never get duels; no activity — one
 * page «только начало»); the praise of each page (a positive line chosen by the count, never a reproach); the calendar
 * of the days; the record of the duels without a bare zero.
 */
export const YEAR_REVIEW = 2026;
/** the album opens by itself at the first login until this day (Tashkent), once per learner on the device */
export const YEAR_AUTO_OPEN_UNTIL = "2027-01-31";
export const YEAR_NOTE_SLUGS = ["y2026", "y2026-kids"] as const;
const TZ = "Asia/Tashkent";

export type YearPage = "cover" | "days" | "learning" | "words" | "game" | "duels" | "end" | "empty";
export type LearningKind = "lessons" | "scenarios" | "readings" | "reviews" | "media";
const KINDS: readonly LearningKind[] = ["lessons", "scenarios", "readings", "reviews", "media"];

/** The finished lessons of the year without duels (duels have their own page). */
export function learningTotal(l: NonNullable<YearReview["learning"]>): number {
  return KINDS.reduce((sum, k) => sum + l[k], 0);
}

export function yearPages(y: YearReview, kid: boolean): YearPage[] {
  if (!y.has_activity) return ["empty"];
  const pages: YearPage[] = ["cover"];
  if (y.days && y.days.active_days > 0) pages.push("days");
  if (y.learning && learningTotal(y.learning) > 0) pages.push("learning");
  if (y.words && y.words.added > 0) pages.push("words");
  if (y.game && y.game.xp_earned > 0) pages.push("game");
  if (!kid && y.duels && y.duels.played > 0) pages.push("duels");
  pages.push("end");
  return pages;
}

/** "ru-zh" → "zh" (the studied language of a pair); anything else — null. */
export function targetOf(pairId: string): string | null {
  const m = /^[a-z]{2}-([a-z]{2})$/.exec(pairId);
  return m ? m[1]! : null;
}

/** BCP 47 tag of a word of the year for the lang attribute (screen readers, fonts). */
export function wordLang(pairId: string): string {
  const t = targetOf(pairId);
  return t === "zh" ? "zh-Hans" : t === "uz" ? "uz-Latn" : (t ?? "en");
}

/** The learning breakdown in the order of the page (zero kinds are left out). */
export function learningRows(l: NonNullable<YearReview["learning"]>): Array<{ key: LearningKind; n: number }> {
  return KINDS.map((key) => ({ key, n: l[key] })).filter((r) => r.n > 0);
}

/**
 * The praise of a page by its count: tier 0 — the first step, 1 — a good start, 2 — a rhythm, 3 — a habit. Every tier is
 * a positive line (the owner, 31.12.2026: «где позитив»); the thresholds are the page's own.
 */
export function tier(n: number, steps: readonly [number, number, number]): 0 | 1 | 2 | 3 {
  if (n >= steps[2]) return 3;
  if (n >= steps[1]) return 2;
  if (n >= steps[0]) return 1;
  return 0;
}
export const DAY_STEPS = [2, 7, 30] as const;
export const LEARN_STEPS = [2, 10, 50] as const;
export const WORD_STEPS = [5, 50, 300] as const;

/** A month of the calendar: Monday-first weeks of day numbers (null — outside the month), the active days. */
export interface CalMonth {
  year: number;
  month: number; // 0..11
  weeks: Array<Array<number | null>>;
  active: Set<number>;
}

/**
 * The calendar of the days page: from the month of the first active day to the month of the last one (at least one
 * month), every month as Monday-first weeks. Dates outside the year or malformed are ignored.
 */
export function calendarMonths(dates: readonly string[], year: number): CalMonth[] {
  const days = dates
    .map((d) => /^(\d{4})-(\d{2})-(\d{2})$/.exec(d))
    .filter((m): m is RegExpExecArray => !!m && Number(m[1]) === year)
    .map((m) => ({ month: Number(m[2]) - 1, day: Number(m[3]) }))
    .filter((d) => d.month >= 0 && d.month < 12 && d.day >= 1 && d.day <= 31);
  if (!days.length) return [];
  const first = Math.min(...days.map((d) => d.month));
  const last = Math.max(...days.map((d) => d.month));
  const out: CalMonth[] = [];
  for (let month = first; month <= last; month += 1) {
    const total = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    const lead = (new Date(Date.UTC(year, month, 1)).getUTCDay() + 6) % 7; // Monday = 0
    const cells: Array<number | null> = [...Array<null>(lead).fill(null), ...Array.from({ length: total }, (_, i) => i + 1)];
    while (cells.length % 7) cells.push(null);
    const weeks: Array<Array<number | null>> = [];
    for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
    out.push({ year, month, weeks, active: new Set(days.filter((d) => d.month === month).map((d) => d.day)) });
  }
  return out;
}

/** The record of the duels as non-zero parts in the order wins, draws, losses (a bare zero is never shown). */
export function duelParts(d: Pick<YearOpponent, "won" | "draws" | "lost">): Array<{ key: "won" | "draws" | "lost"; n: number }> {
  return (["won", "draws", "lost"] as const).map((key) => ({ key, n: d[key] })).filter((p) => p.n > 0);
}

/** The duels praise: 0 — the first duel, 1 — challenges thrown, 2 — wins, 3 — more wins than losses. */
export function duelTier(d: Pick<YearOpponent, "played" | "won" | "lost">): 0 | 1 | 2 | 3 {
  if (d.won > 0 && d.won >= d.lost) return 3;
  if (d.won > 0) return 2;
  return d.played > 1 ? 1 : 0;
}

/** Two letters of a nickname for the avatar when the opponent has no hero picture. */
export function initials(nick: string | null): string {
  const s = (nick ?? "").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  if (!s) return "?";
  const parts = s.split(" ");
  return (parts.length > 1 ? parts[0]![0]! + parts[1]![0]! : s.slice(0, 2)).toUpperCase();
}

/** The local day (Tashkent) of an instant: "YYYY-MM-DD". */
export function tashkentDay(at: Date | string): string {
  const d = typeof at === "string" ? new Date(at) : at;
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
}

/** Badges earned in the year (Tashkent), newest first, at most `max`. */
export function yearBadges(badges: readonly BadgeView[], year: number, max = 6): BadgeView[] {
  return badges
    .filter((b) => b.earned_at && tashkentDay(b.earned_at).startsWith(`${year}-`))
    .sort((a, b) => (b.earned_at ?? "").localeCompare(a.earned_at ?? ""))
    .slice(0, max);
}

/** The auto-opening at login is still on (Tashkent date ≤ YEAR_AUTO_OPEN_UNTIL). */
export function yearAutoOpenActive(now: Date = new Date()): boolean {
  return tashkentDay(now) <= YEAR_AUTO_OPEN_UNTIL;
}

const openedKey = (learnerId: string) => `tilhero.year${YEAR_REVIEW}.opened.${learnerId}`;

/** The album was opened by this learner on this device (light per-device convenience; unavailable storage — null). */
export function yearOpened(learnerId: string): boolean | null {
  try {
    return window.localStorage.getItem(openedKey(learnerId)) === "1";
  } catch {
    return null;
  }
}

export function markYearOpened(learnerId: string): void {
  try {
    window.localStorage.setItem(openedKey(learnerId), "1");
  } catch {
    /* storage unavailable: the unseen note still decides */
  }
}
