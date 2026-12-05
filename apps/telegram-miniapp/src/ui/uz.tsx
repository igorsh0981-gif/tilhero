import { OKINA, scriptIssue, TUTUK } from "@tilhero/contracts/uz";
import { useLayoutEffect, useRef, type RefObject } from "react";
import { useI18n } from "../i18n";

/**
 * Sprint 11 (К4, К8; INTERNAL_API §9; bff.ts «Спринт 11 · поток F»): the input of Uzbek.
 *
 *  - `UzKeys` — a row of three keys under a field of the studied language: `oʻ`, `gʻ`, `ʼ`. A key inserts the canon of
 *    @tilhero/contracts/uz (OKINA U+02BB, TUTUK U+02BC) at the caret (over the selection) and keeps the focus in the
 *    field (the phone keyboard stays open). A reader hears «Вставить oʻ».
 *  - The rules of the text are the shared module only (no copies): the server compares the answer by `uzKey`, so any
 *    apostrophe the keyboard has is right (AT-134); the client only nudges to the Latin script — Cyrillic or characters
 *    in the field (`scriptIssue`) → «Пишите латиницей» and the send button is off (the server would answer 422
 *    ANSWER_INVALID {reason: "script"}).
 *  - The field itself: `lang="uz-Latn"`, no autocapitalize / autocorrect / spellcheck (`UZ_FIELD`).
 *
 * Imported only by lazy screens (the player of a lesson, «Повторение», diagnostics): not in the start bundle.
 */

/** The keys: oʻ, gʻ (the letter with the okina) and the tutuq belgisi. */
export const UZ_KEYS: readonly string[] = [`o${OKINA}`, `g${OKINA}`, TUTUK];

/** Attributes of a field of Uzbek text (with `lang="uz-Latn"` — textLangOf of the target). */
export const UZ_FIELD = { autoCapitalize: "off", autoCorrect: "off", spellCheck: false } as const;

/** A text of Uzbek that is not Latin: Cyrillic or Chinese characters (letters with diacritics are left to the check). */
export function notLatin(text: string): boolean {
  const issue = scriptIssue(text);
  return issue === "cyrillic" || issue === "hanzi";
}

/** `ins` in place of [start, end) of `value` → the new value and the caret after the insert; `max` — the length limit of
 *  the field (an insert that does not fit changes nothing). */
export function insertAt(value: string, ins: string, start: number, end: number, max?: number): { value: string; caret: number } {
  const a = Math.max(0, Math.min(start, value.length));
  const b = Math.max(a, Math.min(end, value.length));
  const next = value.slice(0, a) + ins + value.slice(b);
  if (max !== undefined && next.length > max) return { value, caret: b };
  return { value: next, caret: a + ins.length };
}

type Field = HTMLInputElement | HTMLTextAreaElement;

/** The row of the keys oʻ gʻ ʼ under a field (`field` — its ref: the caret and the focus). */
export function UzKeys(props: { field: RefObject<Field | null>; value: string; onChange: (v: string) => void; disabled?: boolean; maxLength?: number; testId?: string }) {
  const { t } = useI18n();
  const caret = useRef<number | null>(null);
  const id = props.testId ?? "uz-keys";
  useLayoutEffect(() => {
    const el = props.field.current;
    const c = caret.current;
    if (!el || c === null) return;
    caret.current = null;
    try {
      el.focus({ preventScroll: true });
      el.setSelectionRange(c, c);
    } catch {
      /* a field that does not keep a selection */
    }
  });
  const insert = (key: string) => {
    const el = props.field.current;
    const v = props.value;
    const start = el && typeof el.selectionStart === "number" && document.activeElement === el ? el.selectionStart : v.length;
    const end = el && typeof el.selectionEnd === "number" && document.activeElement === el ? el.selectionEnd : start;
    const r = insertAt(v, key, start, end, props.maxLength);
    caret.current = r.caret;
    if (r.value !== v) props.onChange(r.value);
  };
  return (
    <div className="uz-keys" role="group" aria-label={t("uz.keys.group")} data-testid={id}>
      {UZ_KEYS.map((k, i) => (
        <button
          type="button"
          key={k}
          className="chip uz-key"
          lang="uz-Latn"
          aria-label={t("uz.keys.insert", { ch: k })}
          disabled={props.disabled}
          // the field keeps the focus: the phone keyboard does not close on a tap of a key
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => insert(k)}
          data-testid={`${id}-${i}`}
        >
          {k}
        </button>
      ))}
    </div>
  );
}

/** «Пишите латиницей» under a field of Uzbek with Cyrillic or characters in it (`id` — for aria-describedby). */
export function LatinHint({ id, testId = "uz-latin" }: { id: string; testId?: string }) {
  const { t } = useI18n();
  return (
    <p className="uz-latin" id={id} role="status" data-testid={testId}>
      {t("uz.latin")}
    </p>
  );
}
