import type { ConfirmedError } from "@tilhero/contracts/ai";
import type { LessonCheck, LessonCheckItem, LessonSummary } from "@tilhero/contracts/bff";
import { errorType, type ErrorType } from "./lessons";
import { langOfText, type Target } from "./zh";

/**
 * Sprint 11 · stream R: «Проверка урока» in the summary (bff.ts «Спринт 11 · поток R», LessonSummary.check) — every
 * check item of the lesson with ✓ / ✗ right after the lesson (lessons checks them by the key, no waiting for the AI),
 * «4 из 5»; a wrong one — your answer → the right one, the type of the mistake in plain words, «Правило урока»;
 * «Исправить ошибки» repeats the wrong ones in the player (a session kind review, mode fix: «Исправлено N из M»).
 * The evaluation adds to it (its key_errors about free text, the refined types come from lessons) but never replaces it:
 * with a check the summary shows neither «Задания с ошибкой» nor the key errors of these items again.
 */

/** The summary of «Исправить ошибки» (no evaluation is coming: no «оценка появится позже», no polling). */
export const isFixSummary = (s: Pick<LessonSummary, "check"> | null | undefined): boolean => s?.check?.mode === "fix";

/** The type of a wrong item in words (ec.*); a right item — none. Children see no types (CONVENTIONS §8: no terms). */
export function checkErrorType(i: Pick<LessonCheckItem, "correct" | "error_type">, kid: boolean): ErrorType | null {
  if (kid || i.correct || !i.error_type) return null;
  return errorType(i.error_type);
}

/** The key errors not about the items of the check (those are already in the check): the free text of the dialogue
 *  and of the open answer. */
export function otherErrors(errors: readonly ConfirmedError[], check: Pick<LessonCheck, "items"> | null | undefined): ConfirmedError[] {
  if (!check) return [...errors];
  const ids = new Set(check.items.map((i) => i.item_id));
  return errors.filter((e) => !ids.has(e.turn_id));
}

/** all — every item right; some — a part; none — every item wrong (the tone of the score). */
export function checkTone(c: Pick<LessonCheck, "correct" | "total">): "all" | "some" | "none" {
  return c.total > 0 && c.correct >= c.total ? "all" : c.correct === 0 ? "none" : "some";
}

const CYR = /[Ѐ-ӿ]/;
/** `lang` of a text of an item: Cyrillic (a translation) — ru; otherwise the studied language of the check (characters —
 *  Chinese, Uzbek — uz-Latn, English). */
export const checkTextLang = (s: string | null | undefined, base: Target = "en"): string => (s && CYR.test(s) ? "ru" : langOfText(s, base));
