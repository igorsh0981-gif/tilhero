import type { YearReview } from "@tilhero/contracts/bff";

/**
 * 31.12.2026: «Итоги года» — pure rules of the stories screen (no React). The year shown by the screen, the row of
 * «Профиль» and the route year_review; which pages a learner gets (a page whose source is down — its section null — or
 * whose count is zero is skipped; children never get duels; no activity — one page «только начало»).
 */
export const YEAR_REVIEW = 2026;

export type YearPage = "cover" | "days" | "learning" | "words" | "game" | "duels" | "end" | "empty";

export function yearPages(y: YearReview, kid: boolean): YearPage[] {
  if (!y.has_activity) return ["empty"];
  const pages: YearPage[] = ["cover"];
  if (y.days && y.days.active_days > 0) pages.push("days");
  if (y.learning && y.learning.sessions > 0) pages.push("learning");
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
export function learningRows(l: NonNullable<YearReview["learning"]>): Array<{ key: "lessons" | "scenarios" | "readings" | "reviews" | "media"; n: number }> {
  return (["lessons", "scenarios", "readings", "reviews", "media"] as const).map((key) => ({ key, n: l[key] })).filter((r) => r.n > 0);
}
