/**
 * Form parts of the Uzbek content (sprint 11, INTERNAL_API §10): the live line under a text of the target language —
 * what is wrong with its script and apostrophes as the methodist types (uz.ts `uzState` over `@tilhero/contracts/uz`),
 * with «Привести апострофы» (`canon()`: ' ‘ ’ ` ´ → ʻ after o/g, ʼ elsewhere; an explicit ʼ after o/g — moʼjiza —
 * stays); the banner of an editor of an Uzbek course; the steps of a short Uzbek lesson as the learner gets them
 * (lessons micro.py: words → phrases → dialogue; «на слух» only with the server voice of the pair, К7; the gap — only
 * by the exact word of the example, Уточнение 3). No import of fields.tsx (it imports this module).
 */
import { useEffect, useMemo, useState } from "react";
import type { Language, LessonPayload } from "@tilhero/contracts/content";
import { canon } from "@tilhero/contracts/uz";
import { Languages } from "../../api/endpoints";
import { useI18n, type MessageKey } from "../../i18n";
import { lt } from "../../i18n/learner";
import { Icon } from "../../ui/Icon";
import { Btn, cx, Pill } from "../../ui/kit";
import { uzState, UZ_LANG_TAG } from "./uz";

/**
 * The live line of an Uzbek text: errors (UZ_SCRIPT, UZ_APOSTROPHE — red, with the text of the problem), warnings
 * (c not in ch, w, ʼ after o/g — amber) and «Привести апострофы» when `canon` changes the text. Nothing to say — nothing
 * rendered. `id` — referenced by aria-describedby of the field.
 */
export function UzLive({ id, value, onFix, editable, testId, compact }: { id: string; value: string; onFix: (v: string) => void; editable: boolean; testId?: string; compact?: boolean }) {
  const { t } = useI18n();
  const st = uzState(value);
  if (!st) return null;
  const errors: string[] = [];
  if (st.script) errors.push(t(`uzl.script.${st.script}` as MessageKey));
  for (const a of st.apostrophes) errors.push(t(`uzl.ap.${a}` as MessageKey));
  const warns: string[] = [];
  if (st.suspect) warns.push(t(`uzl.suspect.${st.suspect}` as MessageKey));
  if (st.tutuk) warns.push(t("uzl.tutuk"));
  const fixed = st.fixable ? canon(value) : null;
  return (
    <span className={cx("uz-live", compact && "is-compact")} id={id} data-testid={testId} data-state={errors.length ? "bad" : warns.length ? "warn" : "fix"}>
      {errors.length > 0 && (
        <span className="err" role="status">
          <Icon name="alertCircle" />
          <span>{errors.join("; ")}</span>
        </span>
      )}
      {warns.length > 0 && (
        <span className="warn-line" role="status">
          <Icon name="alert" />
          <span>{warns.join("; ")}</span>
        </span>
      )}
      {editable && fixed != null && (
        <Btn size="xs" icon="wrench" label={t("uz.canon")} aria={t("uz.canonAria", { x: fixed })} title={fixed} onClick={() => onFix(fixed)} testId={testId ? `${testId}-canon` : undefined} className="uz-canon" />
      )}
    </span>
  );
}

/** The banner of an editor of Uzbek content: the target language, the canon of apostrophes, К5 (RU only for learners). */
export function UzNote() {
  const { t } = useI18n();
  return (
    <p className="small zh-note uz-note row" data-testid="uz-note">
      <Pill tone="accent" dot={false}>
        {t("zh.target", { l: t("uz.lang") })}
      </Pill>
      <span className="muted">{t("uz.note")}</span>
    </p>
  );
}

/* ---------------------------------------------------------------- the steps of a short Uzbek lesson */

const GROUP_MAX = 4;
const PAIRS_MIN = 3;
const EXAMPLES_MAX = 4;
const ASSEMBLE_MIN = 3;
const ASSEMBLE_MAX = 12;
const EDGE = /^[\s«"'(]+|[\s.,!?;:…»"')]+$/g;
const ELLIPSIS = /\s*(…|\.\.\.)\s*/g;
// the word boundary of Uzbek in lessons (micro.py `_UZ_WORD`): letters, digits, ʻ ʼ and the apostrophes of input
const UZ_WORD = "\\p{L}\\p{N}_'’ʻʼ";

export type UzStepKind = "word_intro" | "meaning_choice" | "en_choice" | "listen_choice" | "match_pairs" | "tip" | "assemble" | "gap_fill" | "roleplay" | "control" | "summary";
export interface UzStep {
  part: "words" | "phrases" | "dialogue";
  kind: UzStepKind;
  /** words of the step (key words of a group, the word of a task, the gap) */
  text: string;
  /** a control item: its type; an assembly / gap: the example */
  detail?: string;
}

/** Groups of 3–4 words in the order of the lesson (micro.py `groups`: 10 → 4+3+3, 8 → 4+4, 5 → 3+2). */
export function groupsOf(n: number): number[][] {
  if (n <= 0) return [];
  const count = Math.ceil(n / GROUP_MAX);
  const base = Math.floor(n / count);
  const extra = n % count;
  const out: number[][] = [];
  let start = 0;
  for (let g = 0; g < count; g++) {
    const size = base + (g < extra ? 1 : 0);
    out.push(Array.from({ length: size }, (_, i) => start + i));
    start += size;
  }
  return out;
}

const wordForms = (en: string): string[] => {
  const out: string[] = [];
  for (const part of en.split("/")) {
    const form = part.replace(ELLIPSIS, " ").replace(EDGE, "").split(/\s+/).filter(Boolean).join(" ");
    if (form.length >= 2 && /[A-Za-z]/.test(form) && !out.includes(form)) out.push(form);
  }
  return out;
};
const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The key word found in an example by its EXACT form (micro.py `find_keyword` for uz): the index of the longest match. */
export function exactKeyword(example: string, words: readonly { en: string }[]): number | null {
  let best: number | null = null;
  let bestLen = 0;
  words.forEach((kw, i) => {
    for (const form of wordForms(kw.en)) {
      const m = new RegExp(`(?<![${UZ_WORD}])${escapeRe(form)}(?![${UZ_WORD}])`, "iu").exec(example);
      if (m && (best == null || m[0].length > bestLen)) {
        best = i;
        bestLen = m[0].length;
      }
    }
  });
  return best;
}

/**
 * The plan of a short lesson of an Uzbek course as the learner gets it (lessons micro.py `build_plan`, plan.lang "uz"):
 * part 1 — the words by groups (acquaintance, then a task per word: meaning / «как сказать» / «на слух» — the last only
 * with the server voice, К7), pairs when ≥ 3 words; part 2 — a tip, then up to 4 examples alternately assembled and with
 * a gap (the gap — only where a key word stands in the example as it is: a word form with an affix goes to the assembly,
 * Уточнение 3), the meaning of the last phrase; part 3 — the dialogue, the control items (gap_fill — typed in), summary.
 */
export function uzLessonSteps(p: Pick<LessonPayload, "key_words" | "examples" | "control_items" | "scenario_id">, voice: boolean): UzStep[] {
  const out: UzStep[] = [];
  const words = p.key_words;
  const cycle: UzStepKind[] = voice ? ["meaning_choice", "en_choice", "listen_choice"] : ["meaning_choice", "en_choice"];
  let n = 0;
  for (const g of groupsOf(words.length)) {
    out.push({ part: "words", kind: "word_intro", text: g.map((i) => words[i]!.en || "—").join(", ") });
    for (const i of g) out.push({ part: "words", kind: cycle[n++ % cycle.length]!, text: words[i]!.en || "—" });
  }
  if (words.length >= PAIRS_MIN) out.push({ part: "words", kind: "match_pairs", text: words.map((w) => w.en || "—").join(", ") });
  out.push({ part: "phrases", kind: "tip", text: "" });
  p.examples.slice(0, EXAMPLES_MAX).forEach((ex, j) => {
    const found = words.length >= 2 ? exactKeyword(ex.en, words) : null;
    const len = ex.en.split(/\s+/).filter(Boolean).length;
    const canAssemble = len >= ASSEMBLE_MIN && len <= ASSEMBLE_MAX;
    let want: "assemble" | "gap_fill" | "" = j % 2 === 0 ? "assemble" : "gap_fill";
    if (want === "gap_fill" && found == null) want = "assemble";
    if (want === "assemble" && !canAssemble) want = found != null ? "gap_fill" : "";
    if (want === "assemble") out.push({ part: "phrases", kind: "assemble", text: ex.en });
    else if (want === "gap_fill" && found != null) out.push({ part: "phrases", kind: "gap_fill", text: words[found]!.en, detail: ex.en });
  });
  if (p.examples.length) out.push({ part: "phrases", kind: "meaning_choice", text: p.examples.at(-1)!.en });
  if (p.scenario_id) out.push({ part: "dialogue", kind: "roleplay", text: p.scenario_id });
  for (const it of p.control_items) out.push({ part: "dialogue", kind: "control", text: it.prompt_en, detail: it.type });
  out.push({ part: "dialogue", kind: "summary", text: "" });
  return out;
}

/** The voice of the target language (Language.tts.provider, the lever of «Языки», Уточнение 4): server | device | null. */
export function useLangVoice(code: string): { voice: string | null; loaded: boolean } {
  const [langs, setLangs] = useState<Language[] | null>(null);
  useEffect(() => {
    let live = true;
    Languages.list().then(
      (r) => live && setLangs(r.items),
      () => live && setLangs([]),
    );
    return () => {
      live = false;
    };
  }, []);
  const voice = langs?.find((l) => l.code === code)?.tts?.provider || null;
  return { voice, loaded: langs != null };
}

/** The steps of the short Uzbek lesson in the preview (the learner sees them one by one; here — all at once). */
export function UzLessonSteps({ payload }: { payload: LessonPayload }) {
  const { t } = useI18n();
  const { voice, loaded } = useLangVoice("uz");
  const [withVoice, setWithVoice] = useState<boolean | null>(null);
  const server = withVoice ?? voice === "server";
  const steps = useMemo(() => uzLessonSteps(payload, server), [payload, server]);
  const parts = ["words", "phrases", "dialogue"] as const;
  return (
    <section className="uz-steps" aria-labelledby="uz-steps-h" data-testid="uz-steps" data-voice={server ? "server" : "none"}>
      <div className="row between">
        <h3 className="h3" id="uz-steps-h">
          {t("uzs.title")}
        </h3>
        <label className="check small">
          <input type="checkbox" checked={server} onChange={(e) => setWithVoice(e.target.checked)} data-testid="uz-steps-voice" />
          <span>{t("uzs.voice")}</span>
        </label>
      </div>
      <p className="xs muted" data-testid="uz-steps-voice-note">
        {!loaded ? t("common.loading") : voice === "server" ? t("uzs.voiceOn") : t("uzs.voiceOff")}
      </p>
      {parts.map((part, k) => (
        <div key={part} className="uz-steps-part">
          <div className="field-label">{t("uzs.part", { n: k + 1, p: t(`uzs.p.${part}` as MessageKey) })}</div>
          <ol className="uz-steps-list">
            {steps
              .filter((s) => s.part === part)
              .map((s, i) => (
                <li key={i} className={cx("uz-step", `is-${s.kind}`)} data-testid={`uz-step-${s.kind}`}>
                  <span className="uz-step-k">{t(`uzs.k.${s.kind}` as MessageKey)}</span>
                  {s.text && (
                    <span className="uz-step-t" lang={s.kind === "roleplay" ? undefined : UZ_LANG_TAG}>
                      {s.kind === "roleplay" ? <span className="mono">{s.text}</span> : s.text}
                    </span>
                  )}
                  {s.kind === "gap_fill" && s.detail && (
                    <span className="xs muted block" lang={UZ_LANG_TAG}>
                      {s.detail}
                    </span>
                  )}
                  {s.kind === "control" && s.detail && <span className="xs muted block">{t(`cit.${s.detail}` as MessageKey)}{s.detail === "gap_fill" ? ` · ${t("uzs.typed")}` : ""}</span>}
                </li>
              ))}
          </ol>
        </div>
      ))}
      <p className="xs muted">{t("uzs.note")}</p>
    </section>
  );
}

/**
 * A learner text of the content in a preview (К5): the interface language when the pair has it, else the first
 * locale of the pair with its own `lang` (ru-uz in the UZ interface — the RU text with lang="ru", as the Mini App's
 * fallback); empty — the placeholder of the preview.
 */
export function LocText({ value, lang, locales, className }: { value: { ru: string; uz: string } | null | undefined; lang: "ru" | "uz"; locales: readonly ("ru" | "uz")[]; className?: string }) {
  const l = locales.includes(lang) ? lang : (locales[0] ?? "ru");
  const text = value?.[l] ?? "";
  if (text.trim())
    return (
      <span className={className} lang={l !== lang ? (l === "uz" ? "uz-Latn" : "ru") : undefined}>
        {text}
      </span>
    );
  return <span className={cx(className, "pv-empty")}>{lt(lang, "empty")}</span>;
}
