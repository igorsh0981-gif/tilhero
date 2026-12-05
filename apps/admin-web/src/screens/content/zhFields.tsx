/**
 * Form parts of the Chinese content (sprint 10, INTERNAL_API §9): the pinyin of a text next to it (tone marks; a live
 * counter «syllables · hanzi», «Цифры → знаки» for a pinyin typed with tone digits) and the helper of the split of a
 * sentence into words — the methodist types the words separated by spaces («我 是 学生 。») and sees the text glued
 * without spaces and whether it matches the sentence; «Разбить по иероглифам» gives a first split to correct. Every
 * field carries `data-path` of the catalog: issues of the checks (zh.ts, the catalog) show at it.
 */
import { useState, type ReactNode } from "react";
import { useI18n } from "../../i18n";
import { Icon } from "../../ui/Icon";
import { Btn, cx, Pill } from "../../ui/kit";
import { fieldId, PathIssues, useEd } from "./fields";
import { marksFromDigits, syllableCount } from "./pinyin";
import { autoTokens, hanziCount, hasHanzi, joinTokens, splitTokens, tokensMatch, tokensText } from "./text";

/** BCP 47 of a pinyin text (Latin script, the pinyin romanisation of Chinese). */
export const PINYIN_LANG = "zh-Latn-pinyin";
const DIGITS = /[a-zA-Züv:][0-5]/;

/** The live state of a pinyin against its text: null — nothing to compare (no hanzi, no pinyin, not in the format). */
export function pinyinCount(text: string, pinyin: string | null | undefined): { s: number; h: number; ok: boolean } | null {
  if (!pinyin?.trim() || !hasHanzi(text) || /\p{Nd}/u.test(text)) return null;
  const n = syllableCount(pinyin);
  if (!n) return null;
  const h = hanziCount(text);
  return { s: n.syllables, h, ok: n.syllables + n.erhua === h };
}

/** Pinyin of a text of the target language (`text` — the hanzi it reads). Empty → null in the payload. */
export function PinyinField({ path, label, value, text, onChange, multiline, rows = 2, className, testId }: { path: string; label: string; value: string | null | undefined; text: string; onChange: (v: string | null) => void; multiline?: boolean; rows?: number; className?: string; testId?: string }) {
  const { t } = useI18n();
  const { editable, issues } = useEd();
  const id = fieldId(path);
  const v = value ?? "";
  const bad = (issues[path]?.length ?? 0) > 0;
  const need = hasHanzi(text);
  const n = multiline ? null : pinyinCount(text, v);
  const digits = DIGITS.test(v);
  const set = (x: string) => onChange(x.trim() ? x : null);
  const common = {
    id,
    value: v,
    lang: PINYIN_LANG,
    disabled: !editable,
    spellCheck: false,
    autoComplete: "off",
    maxLength: 1200,
    "aria-invalid": bad || undefined,
    "aria-required": need || undefined,
    "aria-describedby": [bad ? `${id}-err` : null, `${id}-hint`].filter(Boolean).join(" "),
    "data-path": path,
    "data-testid": testId,
  };
  return (
    <div className={cx("field zh-py-field", className)} data-path={path}>
      <div className="field-top">
        <label htmlFor={id} className={need ? "req" : undefined}>
          {label}
        </label>
        {n && (
          <span className={cx("zh-count", n.ok ? "is-ok" : "is-bad")} data-testid={testId ? `${testId}-count` : undefined} title={n.ok ? t("zh.countOk") : undefined}>
            {t("zh.count", { s: n.s, h: n.h })}
          </span>
        )}
      </div>
      <span className="row nowrap-row zh-py-row">
        {multiline ? (
          <textarea {...common} rows={rows} className={cx("textarea zh-py", bad && "is-invalid")} onChange={(e) => onChange(e.target.value)} />
        ) : (
          <input {...common} className={cx("input zh-py", bad && "is-invalid")} onChange={(e) => set(e.target.value)} />
        )}
        {editable && digits && (
          <Btn size="xs" label={t("zh.digits")} aria={t("zh.digitsAria", { x: marksFromDigits(v) })} onClick={() => onChange(marksFromDigits(v))} testId={testId ? `${testId}-marks` : undefined} />
        )}
      </span>
      <span className="hint" id={`${id}-hint`}>
        {t("zh.pinyinHint")}
      </span>
      <PathIssues path={path} />
    </div>
  );
}

/**
 * The split of a sentence into words (`tokens`): typed through spaces, kept as a list; under it the glued text and
 * whether it is the sentence (TOKENS_MISMATCH — the catalog's rule, shown at once).
 */
export function TokensField({ path, text, value, onChange, className, testId }: { path: string; text: string; value: readonly string[] | null | undefined; onChange: (v: string[]) => void; className?: string; testId?: string }) {
  const { t } = useI18n();
  const { editable, issues } = useEd();
  const [typed, setTyped] = useState<string | null>(null);
  const id = fieldId(path);
  const bad = (issues[path]?.length ?? 0) > 0;
  const list = value ?? [];
  const glued = joinTokens(list);
  const state: "empty" | "ok" | "bad" = !list.length ? "empty" : tokensMatch(text, list) ? "ok" : "bad";
  const canAuto = editable && hasHanzi(text);
  return (
    <div className={cx("field zh-tok-field", className)} data-path={path}>
      <div className="field-top">
        <label htmlFor={id} className={hasHanzi(text) ? "req" : undefined}>
          {t("zh.tokens")}
        </label>
        {canAuto && <Btn size="xs" kind="ghost" icon="layers" label={t("zh.tokensAuto")} title={t("zh.tokensAutoHint")} onClick={() => (setTyped(null), onChange(autoTokens(text)))} testId={testId ? `${testId}-auto` : undefined} />}
      </div>
      <input
        id={id}
        className={cx("input zh-tok", (bad || state === "bad") && "is-invalid")}
        value={typed ?? tokensText(list)}
        lang="zh-Hans"
        disabled={!editable}
        spellCheck={false}
        autoComplete="off"
        maxLength={600}
        placeholder="我 是 学生 。"
        aria-invalid={bad || state === "bad" || undefined}
        aria-describedby={[bad ? `${id}-err` : null, `${id}-hint`, `${id}-state`].filter(Boolean).join(" ")}
        data-path={path}
        data-testid={testId}
        onFocus={() => setTyped(tokensText(list))}
        onBlur={() => setTyped(null)}
        onChange={(e) => {
          setTyped(e.target.value);
          onChange(splitTokens(e.target.value));
        }}
      />
      <span className="hint" id={`${id}-hint`}>
        {t("zh.tokensHint")}
      </span>
      <span className={cx("zh-tok-state", `is-${state}`)} id={`${id}-state`} role="status" data-testid={testId ? `${testId}-state` : undefined} data-state={state}>
        <Icon name={state === "ok" ? "checkCircle" : state === "bad" ? "alert" : "info"} />
        {state === "empty" ? (
          t("zh.tokensEmpty")
        ) : (
          <>
            {t("zh.tokensJoined")}{" "}
            <b lang="zh-Hans" className="zh-hz">
              {glued}
            </b>{" "}
            — {t(state === "ok" ? "zh.tokensOk" : "zh.tokensBad")}
          </>
        )}
      </span>
      <PathIssues path={path} />
    </div>
  );
}

/** A text of the target language with its pinyin above (previews of a lesson, a word card, a set). */
export function HanziPinyin({ hz, py, className, testId, children }: { hz: string; py?: string | null; className?: string; testId?: string; children?: ReactNode }) {
  return (
    <span className={cx("zh-pair", className)} data-testid={testId}>
      {py ? (
        <span className="zh-py-line" lang={PINYIN_LANG}>
          {py}
        </span>
      ) : null}
      <span className="zh-hz" lang="zh-Hans">
        {hz || "—"}
      </span>
      {children}
    </span>
  );
}

/** Pinyin aligned with a changed list (options of an item): by the same text where it is still there, else empty. */
export function alignPinyin(oldTexts: readonly string[], oldPinyin: readonly string[] | null | undefined, newTexts: readonly string[]): string[] {
  const byText = new Map<string, string[]>();
  oldTexts.forEach((x, i) => (byText.get(x) ?? byText.set(x, []).get(x)!).push(oldPinyin?.[i] ?? ""));
  return newTexts.map((x) => byText.get(x)?.shift() ?? "");
}

/** The banner of an editor of Chinese content: what is required besides the English format. */
export function ZhNote() {
  const { t } = useI18n();
  return (
    <p className="small zh-note row" data-testid="zh-note">
      <Pill tone="accent" dot={false}>
        {t("zh.target", { l: t("zh.lang.zh") })}
      </Pill>
      <span className="muted">{t("zh.note")}</span>
    </p>
  );
}
