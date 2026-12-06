/**
 * Lesson editor (LessonPayload, ADM-CONT-01/02): every field of the format — RU/UZ texts with the empty translations
 * highlighted, five stages with minutes and the sum against the lesson length, key words, examples, control items of
 * the four types with their answer key, links to the scenario and the rubric, audience, goals and topics — and the
 * learner preview (the lesson card of the Mini App in RU/UZ). The control items' keys are staff-only: the learner API
 * never returns `answer` (CourseSnapshot).
 * Sprint 10: a lesson of a Chinese course (target zh) has the pinyin next to every text of the target language (key
 * word and its example, example, prompt and options of an item) and the split of each example into words; control
 * items are choice and word order only; the preview shows hanzi with pinyin (`lang="zh-Hans"`).
 * Sprint 11: a lesson of an Uzbek course (target uz) — every text of the target language (key word and its example,
 * example, prompt, options, accepted answers, words of the order) shows its script and apostrophes as typed with
 * «Привести апострофы» (uzFields.tsx UzLive), all four item types (К4: a gap is typed in); the RU-only content of ru-uz
 * (К5) — the UZ tab is gone (Workspace); the preview shows the RU texts in both interfaces and the steps of the short
 * lesson as the learner gets them (uzFields.tsx UzLessonSteps: «на слух» only with the server voice, К7).
 */
import { useState } from "react";
import type { ControlItem, LessonPayload, Localized } from "@tilhero/contracts/content";
import type { UiLang } from "@tilhero/contracts/admin";
import { useI18n, type MessageKey } from "../../i18n";
import { lt } from "../../i18n/learner";
import { Btn, cx, Pill } from "../../ui/kit";
import { Maybe, Phone, PreviewControls } from "../news/parts";
import { CheckGroup, ItemHead, LocField, moveIn, NumField, PathIssues, RefList, removeAt, Sec, SelectField, setAt, targetTag, TextField, useEd, useTarget } from "./fields";
import { answerText, AUDIENCES, BANDS, CONTROL_TYPES, DURATIONS, GOALS, L, splitAnswers, splitWords, STAGE_ORDER, stagesSum, TOPICS } from "./model";
import { useRefs, withCurrent } from "./refs";
import type { TargetLang } from "./text";
import { LOCALES_ALL, UZ_LANG_TAG } from "./uz";
import { LocText, UzLessonSteps, UzLive, UzNote } from "./uzFields";
import { ZH_ITEM_TYPES } from "./zh";
import { alignPinyin, HanziPinyin, PINYIN_LANG, PinyinField, TokensField, ZhNote } from "./zhFields";
import type { EditorProps } from "./Workspace";

type P = LessonPayload;

export function LessonEditor({ payload: p, set }: EditorProps<P>) {
  const { t } = useI18n();
  const refs = useRefs();
  const target = useTarget();
  const zh = target === "zh";
  const uz = target === "uz";
  const tl = targetTag(target);
  const up = <K extends keyof P>(k: K, v: P[K]) => set((x) => ({ ...x, [k]: v }));
  const sum = stagesSum(p.stages);
  const skillOpts = refs.options("skill");
  return (
    <div className="ed" data-testid="lesson-editor" data-target={target}>
      {zh && <ZhNote />}
      {uz && <UzNote />}
      <Sec path="payload" title={t("le.basics")}>
        <div className="form-grid">
          <SelectField path="payload.course_id" label={t("le.course")} value={p.course_id} options={withCurrent(refs.options("course"), p.course_id)} onChange={(v) => up("course_id", v)} required />
          <SelectField path="payload.module_id" label={t("le.module")} value={p.module_id} options={withCurrent(refs.options("module"), p.module_id, t("ct.choose"))} onChange={(v) => up("module_id", v)} required testId="le-module" />
          <LocField path="payload.title" label={t("le.title")} value={p.title} max={120} onChange={(v) => up("title", v)} testId="le-title" />
          <LocField path="payload.goal" label={t("le.goal")} value={p.goal} max={240} onChange={(v) => up("goal", v)} hint={t("le.goalHint")} testId="le-goal" />
          <SelectField path="payload.level" label={t("le.level")} value={p.level} options={BANDS.map((b) => ({ v: b, label: b }))} onChange={(v) => up("level", v)} />
          <SelectField path="payload.kind" label={t("le.kind")} value={p.kind} options={(["core", "optional"] as const).map((k) => ({ v: k, label: t(`le.kind.${k}`) }))} onChange={(v) => up("kind", v)} />
          <SelectField
            path="payload.duration_min"
            label={t("le.duration")}
            value={String(p.duration_min)}
            options={DURATIONS.map((d) => ({ v: String(d), label: t("le.min", { n: d }) }))}
            onChange={(v) => up("duration_min", Number(v) as P["duration_min"])}
            testId="le-duration"
          />
          <CheckGroup path="payload.audience" label={t("ct.audience")} values={p.audience} options={AUDIENCES.map((a) => ({ v: a, label: t(`ageseg.${a}`) }))} onChange={(v) => up("audience", v)} required testId="le-aud" />
          <CheckGroup className="span-2" path="payload.goals" label={t("ct.goals")} values={p.goals} options={GOALS.map((g) => ({ v: g, label: t(`goal.${g}`) }))} onChange={(v) => up("goals", v)} />
          <CheckGroup className="span-2" path="payload.topics" label={t("ct.topics")} values={p.topics} options={TOPICS.map((x) => ({ v: x, label: t(`topic.${x}` as MessageKey) }))} onChange={(v) => up("topics", v)} />
        </div>
      </Sec>

      <Sec path="payload.primary_skill_id" title={t("le.skills")}>
        <div className="form-grid">
          <SelectField className="span-2" path="payload.primary_skill_id" label={t("le.primary")} value={p.primary_skill_id} options={withCurrent(skillOpts, p.primary_skill_id, t("ct.choose"))} onChange={(v) => up("primary_skill_id", v)} required />
          <RefList path="payload.secondary_skill_ids" label={t("le.secondary")} values={p.secondary_skill_ids} options={skillOpts.filter((o) => o.v !== p.primary_skill_id)} max={3} onChange={(v) => up("secondary_skill_ids", v)} />
          <RefList path="payload.prerequisite_skill_ids" label={t("le.prereq")} values={p.prerequisite_skill_ids} options={skillOpts} onChange={(v) => up("prerequisite_skill_ids", v)} />
        </div>
      </Sec>

      <Sec
        path="payload.stages"
        title={t("le.stages")}
        testId="le-stages"
        aside={
          <Pill tone={sum === p.duration_min ? "good" : "bad"} testId="le-sum">
            {t("le.sum", { s: sum, d: p.duration_min })}
          </Pill>
        }
        sub={t("le.stagesHint")}
      >
        <ol className="stage-list">
          {p.stages.map((s, i) => (
            <li key={i} className="stage-row" data-path={`payload.stages[${i}]`}>
              <span className={cx("stage-badge", STAGE_ORDER[i] !== s.type && "is-bad")}>
                <span className="idx">{i + 1}</span>
                {t(`stage.${s.type}` as MessageKey)}
              </span>
              <NumField path={`payload.stages[${i}].minutes`} label={t("le.minutes")} value={s.minutes} min={1} max={10} onChange={(v) => up("stages", setAt(p.stages, i, { ...s, minutes: v }))} testId={`le-min-${i}`} />
              <LocField path={`payload.stages[${i}].instructions`} label={t("le.instructions")} value={s.instructions} max={300} multiline onChange={(v) => up("stages", setAt(p.stages, i, { ...s, instructions: v }))} testId={`le-stage-${i}`} />
            </li>
          ))}
        </ol>
      </Sec>

      <Sec path="payload.key_words" title={t("le.words")} aside={<CountPill n={p.key_words.length} lo={4} hi={12} />} sub={uz ? t("uz.exampleHint") : undefined} testId="le-words">
        {p.key_words.map((k, i) => (
          <div key={i} className="item" data-path={`payload.key_words[${i}]`}>
            <ItemHead n={i + 1} title={k.en || t("le.word")} onUp={i > 0 ? () => up("key_words", moveIn(p.key_words, i, -1)) : undefined} onDown={i < p.key_words.length - 1 ? () => up("key_words", moveIn(p.key_words, i, 1)) : undefined} onRemove={() => up("key_words", removeAt(p.key_words, i))} removeLabel={t("ct.removeN", { n: i + 1 })} />
            <div className="form-grid">
              <TextField path={`payload.key_words[${i}].en`} label={t("le.wordEn")} value={k.en} max={60} required lang={tl} learn onChange={(v) => up("key_words", setAt(p.key_words, i, { ...k, en: v }))} testId={`le-word-${i}`} />
              {zh && <PinyinField path={`payload.key_words[${i}].pinyin`} label={t("le.pinyin")} value={k.pinyin} text={k.en} onChange={(v) => up("key_words", setAt(p.key_words, i, { ...k, pinyin: v }))} testId={`le-word-py-${i}`} />}
              <LocField path={`payload.key_words[${i}].gloss`} label={t("le.gloss")} value={k.gloss} max={120} onChange={(v) => up("key_words", setAt(p.key_words, i, { ...k, gloss: v }))} />
              <TextField className="span-2" path={`payload.key_words[${i}].example_en`} label={t("le.exampleEn")} value={k.example_en} max={160} required lang={tl} learn onChange={(v) => up("key_words", setAt(p.key_words, i, { ...k, example_en: v }))} testId={`le-word-ex-${i}`} />
              {zh && (
                <>
                  <PinyinField path={`payload.key_words[${i}].example_pinyin`} label={t("le.examplePinyin")} value={k.example_pinyin} text={k.example_en} onChange={(v) => up("key_words", setAt(p.key_words, i, { ...k, example_pinyin: v }))} testId={`le-word-expy-${i}`} />
                  <TokensField path={`payload.key_words[${i}].example_tokens`} text={k.example_en} value={k.example_tokens} onChange={(v) => up("key_words", setAt(p.key_words, i, { ...k, example_tokens: v }))} testId={`le-word-tok-${i}`} />
                </>
              )}
            </div>
          </div>
        ))}
        <AddBtn label={t("le.addWord")} disabled={p.key_words.length >= 12} onClick={() => up("key_words", [...p.key_words, zh ? { en: "", gloss: L(), example_en: "", pinyin: null, example_pinyin: null, example_tokens: [] } : { en: "", gloss: L(), example_en: "" }])} testId="le-add-word" />
      </Sec>

      <Sec path="payload.examples" title={t("le.examples")} aside={<CountPill n={p.examples.length} lo={2} hi={8} />}>
        {p.examples.map((x, i) => (
          <div key={i} className="item" data-path={`payload.examples[${i}]`}>
            <ItemHead n={i + 1} title={x.en || t("le.example")} onRemove={() => up("examples", removeAt(p.examples, i))} removeLabel={t("ct.removeN", { n: i + 1 })} />
            <div className="form-grid">
              <TextField path={`payload.examples[${i}].en`} label={t("le.exampleEn")} value={x.en} max={200} required lang={tl} learn onChange={(v) => up("examples", setAt(p.examples, i, { ...x, en: v }))} testId={`le-ex-${i}`} />
              <LocField path={`payload.examples[${i}].gloss`} label={t("le.gloss")} value={x.gloss} max={240} onChange={(v) => up("examples", setAt(p.examples, i, { ...x, gloss: v }))} />
              {zh && (
                <>
                  <PinyinField path={`payload.examples[${i}].pinyin`} label={t("zh.pinyin")} value={x.pinyin} text={x.en} onChange={(v) => up("examples", setAt(p.examples, i, { ...x, pinyin: v }))} testId={`le-ex-py-${i}`} />
                  <TokensField path={`payload.examples[${i}].tokens`} text={x.en} value={x.tokens} onChange={(v) => up("examples", setAt(p.examples, i, { ...x, tokens: v }))} testId={`le-ex-tok-${i}`} />
                </>
              )}
            </div>
          </div>
        ))}
        <AddBtn label={t("le.addExample")} disabled={p.examples.length >= 8} onClick={() => up("examples", [...p.examples, zh ? { en: "", gloss: L(), pinyin: null, tokens: [] } : { en: "", gloss: L() }])} testId="le-add-example" />
      </Sec>

      <Sec path="payload.control_items" title={t("le.control")} aside={<CountPill n={p.control_items.length} lo={3} hi={null} />} sub={zh ? `${t("le.controlHint")} ${t("zh.itemTypes")}` : t("le.controlHint")} testId="le-control">
        {p.control_items.map((it, i) => (
          <ControlItemEditor key={i} i={i} it={it} n={p.control_items.length} skills={skillOpts} target={target} onChange={(v) => up("control_items", setAt(p.control_items, i, v))} onRemove={() => up("control_items", removeAt(p.control_items, i))} onMove={(d) => up("control_items", moveIn(p.control_items, i, d))} />
        ))}
        <AddBtn
          label={t("le.addItem")}
          onClick={() =>
            up("control_items", [
              ...p.control_items,
              { item_id: `ci-${String(p.control_items.length + 1).padStart(2, "0")}`, type: "single_choice", skill_id: p.primary_skill_id, instruction: L(), prompt_en: "", options: ["", ""], answer: 0, ...(zh ? { prompt_pinyin: null, options_pinyin: ["", ""] } : {}) },
            ])
          }
          testId="le-add-item"
        />
      </Sec>

      <Sec path="payload.rubric_id" title={t("le.links")}>
        <div className="form-grid">
          <SelectField path="payload.scenario_id" label={t("le.scenario")} value={p.scenario_id ?? ""} options={withCurrent(refs.options("scenario"), p.scenario_id, t("le.noScenario"))} onChange={(v) => up("scenario_id", v || null)} />
          <SelectField path="payload.rubric_id" label={t("le.rubric")} value={p.rubric_id} options={withCurrent(refs.options("rubric"), p.rubric_id, t("ct.choose"))} onChange={(v) => up("rubric_id", v)} required />
        </div>
      </Sec>

      <Sec path="payload.hints" title={t("le.hints")} aside={<CountPill n={p.hints.length} lo={0} hi={5} />}>
        {p.hints.map((h, i) => (
          <div key={i} className="item" data-path={`payload.hints[${i}]`}>
            <ItemHead n={i + 1} title={t("le.hint")} onRemove={() => up("hints", removeAt(p.hints, i))} removeLabel={t("ct.removeN", { n: i + 1 })} />
            <LocField path={`payload.hints[${i}]`} label={t("le.hint")} value={h} max={200} onChange={(v) => up("hints", setAt(p.hints, i, v))} />
          </div>
        ))}
        <AddBtn label={t("le.addHint")} disabled={p.hints.length >= 5} onClick={() => up("hints", [...p.hints, L()])} />
      </Sec>
    </div>
  );
}

export function CountPill({ n, lo, hi }: { n: number; lo: number; hi: number | null }) {
  const { t } = useI18n();
  const ok = n >= lo && (hi == null || n <= hi);
  return <Pill tone={ok ? "good" : "bad"}>{hi == null ? t("ct.countMin", { n, lo }) : t("ct.countRange", { n, lo, hi })}</Pill>;
}

export function AddBtn({ label, onClick, disabled, testId }: { label: string; onClick: () => void; disabled?: boolean; testId?: string }) {
  const { editable } = useEd();
  if (!editable) return null;
  return <Btn size="sm" icon="plus" label={label} disabled={disabled} onClick={onClick} testId={testId} />;
}

/* ---------------------------------------------------------------- control item */

function ControlItemEditor({ i, it, n, skills, target = "en", onChange, onRemove, onMove }: { i: number; it: ControlItem; n: number; skills: Array<{ v: string; label: string }>; target?: TargetLang; onChange: (v: ControlItem) => void; onRemove: () => void; onMove: (d: number) => void }) {
  const { t } = useI18n();
  const { editable } = useEd();
  const path = `payload.control_items[${i}]`;
  const zh = target === "zh";
  const uz = target === "uz";
  const tl = targetTag(target);
  const choice = it.type === "single_choice" || it.type === "translate_choice";
  const setType = (type: ControlItem["type"]) => {
    const next: ControlItem = { ...it, type };
    if (type === "single_choice" || type === "translate_choice") Object.assign(next, { options: it.options.length >= 2 && !choice ? it.options : choice ? it.options : ["", ""], answer: typeof it.answer === "number" ? it.answer : 0 });
    else if (type === "gap_fill") Object.assign(next, { options: [], answer: Array.isArray(it.answer) ? it.answer : [] });
    else Object.assign(next, { options: [], answer: [] });
    if (zh) next.options_pinyin = alignPinyin(it.options, it.options_pinyin, next.options);
    onChange(next);
  };
  /** options changed: their pinyin follows them (zh) */
  const setOptions = (options: string[], extra: Partial<ControlItem> = {}) => onChange({ ...it, ...extra, options, ...(zh ? { options_pinyin: alignPinyin(it.options, it.options_pinyin, options) } : {}) });
  const setOptionPinyin = (j: number, v: string) => {
    const xs = it.options.map((_, k) => it.options_pinyin?.[k] ?? "");
    xs[j] = v;
    onChange({ ...it, options_pinyin: xs });
  };
  return (
    <div className="item" data-path={path} data-testid={`le-item-${i}`}>
      <ItemHead n={i + 1} title={`${it.item_id} · ${t(`cit.${it.type}` as MessageKey)}`} onUp={i > 0 ? () => onMove(-1) : undefined} onDown={i < n - 1 ? () => onMove(1) : undefined} onRemove={onRemove} removeLabel={t("ct.removeN", { n: i + 1 })} />
      <div className="form-grid">
        <TextField path={`${path}.item_id`} label={t("le.itemId")} value={it.item_id} mono max={64} onChange={(v) => onChange({ ...it, item_id: v })} />
        <SelectField path={`${path}.type`} label={t("le.itemType")} value={it.type} options={CONTROL_TYPES.map((x) => ({ v: x, label: t(`cit.${x}` as MessageKey), disabled: zh && !(ZH_ITEM_TYPES as readonly string[]).includes(x) && x !== it.type }))} onChange={setType} testId={`le-item-type-${i}`} />
        <SelectField className="span-2" path={`${path}.skill_id`} label={t("le.itemSkill")} value={it.skill_id} options={withCurrent(skills, it.skill_id, t("ct.choose"))} onChange={(v) => onChange({ ...it, skill_id: v })} required />
        <LocField path={`${path}.instruction`} label={t("le.instruction")} value={it.instruction} max={200} onChange={(v: Localized) => onChange({ ...it, instruction: v })} testId={`le-item-ins-${i}`} />
        <TextField path={`${path}.prompt_en`} label={t("le.prompt")} value={it.prompt_en} max={240} required lang={tl} learn onChange={(v) => onChange({ ...it, prompt_en: v })} testId={`le-item-prompt-${i}`} hint={it.type === "gap_fill" ? t("le.gapHint") : undefined} />
        {zh && <PinyinField path={`${path}.prompt_pinyin`} label={t("zh.promptPinyin")} value={it.prompt_pinyin} text={it.prompt_en} onChange={(v) => onChange({ ...it, prompt_pinyin: v })} testId={`le-item-prompt-py-${i}`} />}
      </div>
      {choice && (
        <fieldset className="field fs" data-path={`${path}.options`}>
          <legend className="field-label">{t("le.options")}</legend>
          <ol className="opt-list">
            {it.options.map((o, j) => (
              <li key={j} className={cx("opt", it.answer === j && "is-key")}>
                <label className="check" title={t("le.correct")}>
                  <input type="radio" name={`ans-${i}`} checked={it.answer === j} disabled={!editable} onChange={() => onChange({ ...it, answer: j })} aria-label={t("le.correctN", { x: String.fromCharCode(65 + j) })} data-path={`${path}.answer`} data-testid={`le-ans-${i}-${j}`} />
                  <span className="mono">{String.fromCharCode(65 + j)}</span>
                </label>
                <input
                  className="input"
                  value={o}
                  disabled={!editable}
                  lang={tl}
                  spellCheck={uz ? false : undefined}
                  aria-label={t("le.optionN", { x: String.fromCharCode(65 + j) })}
                  aria-describedby={uz ? `le-opt-uz-${i}-${j}` : undefined}
                  data-path={`${path}.options[${j}]`}
                  onChange={(e) => onChange({ ...it, options: setAt(it.options, j, e.target.value) })}
                  data-testid={`le-opt-${i}-${j}`}
                />
                {zh && (
                  <input
                    className={cx("input zh-py", ((it.options_pinyin?.length ?? 0) !== it.options.length || !it.options_pinyin?.[j]?.trim()) && "is-soft")}
                    value={it.options_pinyin?.[j] ?? ""}
                    disabled={!editable}
                    lang={PINYIN_LANG}
                    spellCheck={false}
                    placeholder={t("zh.pinyin")}
                    aria-label={t("zh.optionPinyin", { x: String.fromCharCode(65 + j) })}
                    data-path={`${path}.options_pinyin[${j}]`}
                    onChange={(e) => setOptionPinyin(j, e.target.value)}
                    data-testid={`le-opt-py-${i}-${j}`}
                  />
                )}
                {editable && it.options.length > 2 && (
                  <Btn
                    size="xs"
                    kind="ghost"
                    icon="x"
                    aria={t("le.removeOption", { x: String.fromCharCode(65 + j) })}
                    onClick={() => setOptions(removeAt(it.options, j), { answer: typeof it.answer === "number" ? (it.answer === j ? 0 : it.answer > j ? it.answer - 1 : it.answer) : 0 })}
                  />
                )}
                {(zh || uz) && <PathIssues path={`${path}.options[${j}]`} />}
                {zh && <PathIssues path={`${path}.options_pinyin[${j}]`} />}
                {uz && <UzLive id={`le-opt-uz-${i}-${j}`} value={o} editable={editable} onFix={(v) => onChange({ ...it, options: setAt(it.options, j, v) })} testId={`le-opt-${i}-${j}-uz`} compact />}
              </li>
            ))}
          </ol>
          {editable && it.options.length < 6 && <Btn size="xs" icon="plus" label={t("le.addOption")} onClick={() => setOptions([...it.options, ""])} />}
          <PathIssues path={`${path}.options`} />
          <PathIssues path={`${path}.answer`} />
          {zh && <PathIssues path={`${path}.options_pinyin`} />}
        </fieldset>
      )}
      {it.type === "gap_fill" && (
        <TextField path={`${path}.answer`} label={t("le.accepted")} value={Array.isArray(it.answer) ? it.answer.join(", ") : ""} max={200} lang={uz ? UZ_LANG_TAG : undefined} learn hint={uz ? `${t("le.acceptedHint")} ${t("uz.gapHint")}` : t("le.acceptedHint")} onChange={(v) => onChange({ ...it, answer: splitAnswers(v) })} testId={`le-gap-${i}`} />
      )}
      {it.type === "order_words" && (
        <div className="form-grid">
          <TextField path={`${path}.options`} label={t("le.shuffled")} value={it.options.join(" ")} max={200} lang={tl} learn hint={t("le.wordsHint")} onChange={(v) => setOptions(splitWords(v))} testId={`le-shuffled-${i}`} />
          <TextField path={`${path}.answer`} label={t("le.order")} value={Array.isArray(it.answer) ? it.answer.join(" ") : ""} max={200} lang={tl} learn hint={t("le.wordsHint")} onChange={(v) => onChange({ ...it, answer: splitWords(v) })} testId={`le-order-${i}`} />
        </div>
      )}
      {uz && !choice && (
        <>
          {it.type === "order_words" && it.options.map((_, j) => <PathIssues key={`o${j}`} path={`${path}.options[${j}]`} />)}
          {Array.isArray(it.answer) && it.answer.map((_, j) => <PathIssues key={`a${j}`} path={`${path}.answer[${j}]`} />)}
        </>
      )}
      {it.type === "order_words" && zh && it.options.length > 0 && (
        <fieldset className="field fs" data-path={`${path}.options_pinyin`}>
          <legend className="field-label">{t("zh.wordsPinyin")}</legend>
          <ol className="opt-list zh-words-py">
            {it.options.map((o, j) => (
              <li key={j} className="opt">
                <b lang="zh-Hans" className="zh-hz">
                  {o}
                </b>
                <input className="input zh-py" value={it.options_pinyin?.[j] ?? ""} disabled={!editable} lang={PINYIN_LANG} spellCheck={false} aria-label={t("zh.wordPinyin", { w: o })} data-path={`${path}.options_pinyin[${j}]`} onChange={(e) => setOptionPinyin(j, e.target.value)} data-testid={`le-word-py-${i}-${j}`} />
                <PathIssues path={`${path}.options[${j}]`} />
                <PathIssues path={`${path}.options_pinyin[${j}]`} />
              </li>
            ))}
          </ol>
          <PathIssues path={`${path}.options_pinyin`} />
        </fieldset>
      )}
      <p className="xs key-line" data-testid={`le-key-${i}`}>
        <b>{t("le.key")}</b> <span className="mono" lang={zh ? "zh-Hans" : uz ? UZ_LANG_TAG : undefined}>{answerText(it.type, it.options, it.answer)}</span>
      </p>
    </div>
  );
}

/* ---------------------------------------------------------------- learner preview */

export function LessonPreview({ payload: p, target = "en", locales = LOCALES_ALL }: { payload: P; target?: TargetLang; locales?: readonly UiLang[] }) {
  const { t } = useI18n();
  const tl = targetTag(target);
  const [lang, setLang] = useState<UiLang>("ru");
  const [dark, setDark] = useState(false);
  const total = stagesSum(p.stages);
  return (
    <div className="stack sm lesson-pv" data-testid="lesson-preview">
      <div className="row between">
        <span className="field-label">{t("le.previewT")}</span>
        <PreviewControls lang={lang} setLang={setLang} dark={dark} setDark={setDark} />
      </div>
      <Phone dark={dark} label={t("le.previewLabel", { l: lang.toUpperCase() })} testId="lesson-phone">
        <div className="mx-lesson" lang={lang === "uz" ? "uz-Latn" : "ru"}>
          <div className="mx-cap">
            {lt(lang, "ls.lesson")} · {lt(lang, "ls.level", { l: p.level })} · {lt(lang, "ls.min", { n: p.duration_min })}
          </div>
          <div className="mx-card" data-testid="lesson-pv-card">
            <span className="mx-pill">{lt(lang, p.kind === "core" ? "ls.core" : "ls.optional")}</span>
            <LocText value={p.title} lang={lang} locales={locales} className="mx-t" />
            <div className="mx-sub">{lt(lang, "ls.goal")}</div>
            <LocText value={p.goal} lang={lang} locales={locales} className="mx-text" />
          </div>
          <div className="mx-sec-h">{lt(lang, "ls.stages")}</div>
          <ol className="mx-stages">
            {p.stages.map((s, i) => (
              <li key={i}>
                <span className="mx-dot" aria-hidden="true" />
                <span className="grow">
                  <b>{lt(lang, `ls.st.${s.type}`)}</b>
                  <LocText value={s.instructions} lang={lang} locales={locales} className="mx-text block" />
                </span>
                <span className="mx-sub">{lt(lang, "ls.min", { n: s.minutes })}</span>
              </li>
            ))}
          </ol>
          {total !== p.duration_min && <div className="pv-empty">{t("le.sum", { s: total, d: p.duration_min })}</div>}
          {p.key_words.length > 0 && (
            <>
              <div className="mx-sec-h">{lt(lang, "ls.words")}</div>
              <div className="mx-words">
                {p.key_words.map((k, i) =>
                  target === "zh" ? (
                    <span key={i} className="mx-word" data-testid={`lesson-pv-word-${i}`}>
                      <HanziPinyin hz={k.en} py={k.pinyin} /> <Maybe text={k.gloss[lang]} lang={lang} />
                    </span>
                  ) : (
                    <span key={i} className="mx-word" data-testid={`lesson-pv-word-${i}`}>
                      <b lang={tl}>{k.en}</b> <LocText value={k.gloss} lang={lang} locales={locales} />
                    </span>
                  ),
                )}
              </div>
            </>
          )}
          {p.examples.length > 0 && (
            <>
              <div className="mx-sec-h">{lt(lang, "ls.examples")}</div>
              {p.examples.slice(0, 3).map((x, i) => (
                <div key={i} className="mx-ex">
                  {target === "zh" ? <HanziPinyin hz={x.en} py={x.pinyin} className="block" /> : <b lang={tl}>{x.en}</b>}
                  <LocText value={x.gloss} lang={lang} locales={locales} className="mx-text block" />
                </div>
              ))}
            </>
          )}
          <span className="mx-btn">{lt(lang, "ls.start")}</span>
        </div>
      </Phone>
      <p className="xs muted">{t("le.previewNote")}</p>
      {target === "uz" && <UzLessonSteps payload={p} />}
    </div>
  );
}

