/**
 * Word set editor (sprint 9, content.ts WordSetPayload, INTERNAL_API §1.1, AT-113/114): the fields of the set (course,
 * RU/UZ title and description, category «Части речи» / «Темы» with its part of speech or topic, level, audience, icon,
 * order) and the table of words — add, remove, reorder; each word: English, part of speech, forms (irregular verbs —
 * V2, V3), RU/UZ translation, example with its translation and a stable id (the key of the learner's memory card:
 * never changes once saved). Every cell carries `data-path` of the catalog, so the issues of the check (client rules of
 * wordSets.ts, the catalog's 422 CONTENT_INVALID) show at the very field, «→ к полю» focuses it. The preview draws the
 * set and the word card as the Mini App does (word, listen, translation, example) in RU or UZ.
 * Sprint 10: a set of a Chinese course (target zh) — each word has its pinyin, the example its pinyin and split into
 * words (the helper: words through spaces), no forms; the id of a new word follows its pinyin (学习 xuéxí → «xuexi»);
 * the preview draws hanzi with pinyin (`lang="zh-Hans"`).
 * Sprint 11: a set of an Uzbek course (target uz) — the word, its forms and the example show their script and
 * apostrophes as typed with «Привести апострофы» (uzFields.tsx UzLive); the word is found in its example with its
 * affixes (`containsWord`); the forms cell says when forms are needed (a verb with a short stem — demoq → dedi, an
 * alternation the rules miss); the id of a new word follows the word without apostrophes (oʻgʻil → «ogil»); ru-uz —
 * translations RU only (К5); the preview shows the RU texts in both interfaces.
 */
import { useMemo, useState } from "react";
import type { PartOfSpeech, TopicCode, WordSetCategory, WordSetIcon, WordSetPayload, WordSetWord, WordTopicExtra } from "@tilhero/contracts/content";
import type { UiLang } from "@tilhero/contracts/admin";
import { useI18n, type MessageKey } from "../../i18n";
import { lt, ltn } from "../../i18n/learner";
import { Icon } from "../../ui/Icon";
import { Btn, cx, Pill } from "../../ui/kit";
import { Phone, PreviewControls } from "../news/parts";
import { CheckGroup, fieldId, LocField, moveIn, NumField, PathIssues, removeAt, Sec, SelectField, setAt, useEd, useLocales, useTarget } from "./fields";
import { PARTS_OF_SPEECH } from "./glossary";
import { AddBtn, CountPill } from "./LessonEditor";
import { AUDIENCES, BANDS, issuesUnder, TOPICS } from "./model";
import { useRefs, withCurrent } from "./refs";
import type { TargetLang } from "./text";
import { LOCALES_ALL, UZ_LANG_TAG } from "./uz";
import { LocText, UzLive, UzNote } from "./uzFields";
import { emptyWord, emptyZhWord, exampleHasWord, idFollows, IRREGULAR_ICON, KIDS_STOP_TOPICS, splitForms, uzFormsHint, WORD_SET, WORD_SET_ICONS, WORD_TOPIC_EXTRAS, wordIdFor } from "./wordSets";
import { HanziPinyin, PINYIN_LANG, pinyinCount, TokensField, ZhNote } from "./zhFields";
import type { EditorProps } from "./Workspace";

type P = WordSetPayload;
type Topic = TopicCode | WordTopicExtra;

/** Label of a set topic: the onboarding topics (`topic.*`) and the topics of word sets (`wtop.*`). */
export function useTopicLabel() {
  const { t } = useI18n();
  return (x: Topic) => ((TOPICS as readonly string[]).includes(x) ? t(`topic.${x}` as MessageKey) : t(`wtop.${x}` as MessageKey));
}

export function WordSetEditor({ payload: p, set, ver }: EditorProps<P>) {
  const { t } = useI18n();
  const refs = useRefs();
  const target = useTarget();
  const zh = target === "zh";
  const uz = target === "uz";
  const topicLabel = useTopicLabel();
  const up = <K extends keyof P>(k: K, v: P[K]) => set((x) => ({ ...x, [k]: v }));
  /** ids of the saved version: a learner's card may already point at them — they never change */
  const saved = useMemo(() => new Set(((ver?.payload as P | undefined)?.words ?? []).map((w) => w.word_id)), [ver]);
  const setCategory = (category: WordSetCategory) =>
    set((x) => ({ ...x, category, part_of_speech: category === "pos" ? x.part_of_speech : null, topic: category === "topic" ? x.topic : null }));
  const addWord = () =>
    set((x) => {
      const taken = new Set(x.words.map((w) => w.word_id));
      const pos: PartOfSpeech = x.category === "pos" && x.part_of_speech ? x.part_of_speech : "noun";
      return { ...x, words: [...x.words, (zh ? emptyZhWord : emptyWord)(wordIdFor("", taken), pos)] };
    });
  const setWord = (i: number, fn: (w: WordSetWord, others: Set<string>) => WordSetWord) =>
    set((x) => {
      const others = new Set(x.words.filter((_, j) => j !== i).map((w) => w.word_id));
      return { ...x, words: setAt(x.words, i, fn(x.words[i]!, others)) };
    });
  const irregular = p.icon === IRREGULAR_ICON;
  const showPos = p.category === "pos" || p.part_of_speech != null;
  const showTopic = p.category === "topic" || p.topic != null;
  const topicOptions = [...WORD_TOPIC_EXTRAS, ...TOPICS].map((x) => ({ v: x as string, label: topicLabel(x), disabled: p.audience.includes("kids") && KIDS_STOP_TOPICS.includes(x) && p.topic !== x }));
  return (
    <div className="ed" data-testid="wse-editor" data-target={target}>
      {zh && <ZhNote />}
      {uz && <UzNote />}
      <Sec path="payload" title={t("ws.basics")}>
        <div className="form-grid">
          <SelectField path="payload.course_id" label={t("le.course")} value={p.course_id} options={withCurrent(refs.options("course"), p.course_id, t("ct.choose"))} onChange={(v) => up("course_id", v)} required />
          <SelectField path="payload.level" label={t("le.level")} value={p.level} options={BANDS.map((b) => ({ v: b, label: b }))} onChange={(v) => up("level", v)} testId="wse-level" />
          <LocField path="payload.title" label={t("ws.title")} value={p.title} max={WORD_SET.titleMax} onChange={(v) => up("title", v)} hint={t("ws.titleHint")} testId="wse-title" />
          <LocField path="payload.description" label={t("ws.description")} value={p.description} max={WORD_SET.descriptionMax} multiline onChange={(v) => up("description", v)} testId="wse-desc" />
          <SelectField<WordSetCategory>
            path="payload.category"
            label={t("ws.category")}
            value={p.category}
            options={(["pos", "topic"] as const).map((c) => ({ v: c, label: t(`wcat.${c}`) }))}
            onChange={setCategory}
            hint={t("ws.categoryHint")}
            testId="wse-category"
          />
          {showPos && (
            <SelectField
              path="payload.part_of_speech"
              label={t("ws.pos")}
              value={p.part_of_speech ?? ""}
              options={[{ v: "", label: t("ct.choose") }, ...PARTS_OF_SPEECH.map((x) => ({ v: x, label: t(`pos.${x}` as MessageKey) }))]}
              onChange={(v) => up("part_of_speech", (v || null) as PartOfSpeech | null)}
              required={p.category === "pos"}
              testId="wse-pos"
            />
          )}
          {showTopic && (
            <SelectField path="payload.topic" label={t("ws.topic")} value={p.topic ?? ""} options={[{ v: "", label: t("ct.choose") }, ...topicOptions]} onChange={(v) => up("topic", (v || null) as Topic | null)} required={p.category === "topic"} testId="wse-topic" />
          )}
          <CheckGroup path="payload.audience" label={t("ct.audience")} values={p.audience} options={AUDIENCES.map((a) => ({ v: a, label: t(`ageseg.${a}`) }))} onChange={(v) => up("audience", v)} required testId="wse-aud" />
          <SelectField<WordSetIcon>
            path="payload.icon"
            label={t("ws.icon")}
            value={p.icon}
            options={WORD_SET_ICONS.map((x) => ({ v: x, label: t(`wicon.${x}` as MessageKey), disabled: (zh || uz) && x === IRREGULAR_ICON && p.icon !== x }))}
            onChange={(v) => up("icon", v)}
            hint={irregular ? t("ws.irregularHint") : t("ws.iconHint")}
            testId="wse-icon"
          />
          <NumField path="payload.order" label={t("ws.order")} value={p.order} min={0} max={WORD_SET.orderMax} onChange={(v) => up("order", v)} testId="wse-order" />
        </div>
        {p.audience.includes("kids") && <p className="xs muted">{t("ws.kidsHint")}</p>}
      </Sec>

      <Sec path="payload.words" title={t("ws.words")} aside={<CountPill n={p.words.length} lo={WORD_SET.wordsMin} hi={WORD_SET.wordsMax} />} sub={uz ? `${t("ws.wordsHint")} ${t("uzw.wordsHint")}` : t("ws.wordsHint")} testId="wse-words">
        {p.words.length ? (
          <ol className="ws-words" aria-label={t("ws.words")}>
            {p.words.map((w, i) => (
              <WordRow
                key={i}
                i={i}
                w={w}
                n={p.words.length}
                locked={saved.has(w.word_id)}
                irregular={irregular}
                target={target}
                setWord={(fn) => setWord(i, fn)}
                onMove={(d) => up("words", moveIn(p.words, i, d))}
                onRemove={() => up("words", removeAt(p.words, i))}
              />
            ))}
          </ol>
        ) : (
          <p className="small muted" data-testid="wse-no-words">
            {t("ws.noWords")}
          </p>
        )}
        <AddBtn label={t("ws.addWord")} disabled={p.words.length >= WORD_SET.wordsMax} onClick={addWord} testId="wse-add-word" />
      </Sec>
    </div>
  );
}

/* ---------------------------------------------------------------- one word of the table */

function WordRow({ i, w, n, locked, irregular, target = "en", setWord, onMove, onRemove }: { i: number; w: WordSetWord; n: number; locked: boolean; irregular: boolean; target?: TargetLang; setWord: (fn: (w: WordSetWord, others: Set<string>) => WordSetWord) => void; onMove: (d: number) => void; onRemove: () => void }) {
  const { t } = useI18n();
  const { editable, issues, lang } = useEd();
  const path = `payload.words[${i}]`;
  const bad = issuesUnder(issues, path).length > 0;
  const num = i + 1;
  const zh = target === "zh";
  const uz = target === "uz";
  const locales = useLocales();
  const setEn = (en: string) =>
    setWord((x, others) => {
      if (zh) return { ...x, en };
      // a new word follows its English (sprint 11: its Uzbek without apostrophes) until saved; a saved id is the key of
      // learners' cards — it stays
      const follows = !locked && idFollows(x.word_id, x.en, target);
      return { ...x, en, word_id: follows ? wordIdFor(en, others, target) : x.word_id };
    });
  /** sprint 10: a new Chinese word follows its pinyin (xuéxí → xuexi) until saved */
  const setPinyin = (v: string) =>
    setWord((x, others) => {
      const pinyin = v.trim() ? v : null;
      const follows = !locked && idFollows(x.word_id, x.pinyin ?? "", "zh");
      return { ...x, pinyin, word_id: follows ? wordIdFor(v, others, "zh") : x.word_id };
    });
  const other: UiLang = lang === "ru" ? "uz" : "ru";
  // sprint 11 (К5): the other translation is a reference only when the pair has that locale
  const ref = (v: { ru: string; uz: string }) => (locales.includes(other) ? v[other] : undefined);
  const count = zh ? pinyinCount(w.en, w.pinyin) : null;
  const formsHint = uz ? uzFormsHint(w) : null;
  return (
    <li className={cx("ws-word", bad && "is-bad")} data-path={path} data-testid={`wse-word-${i}`}>
      <div className="ws-word-h">
        <span className="idx">{num}</span>
        {zh ? (
          <span className="grow">
            <HanziPinyin hz={w.en || t("ws.word")} py={w.pinyin} className="ws-word-zh" />
          </span>
        ) : (
          <b className="grow" lang={uz ? UZ_LANG_TAG : "en"}>
            {w.en || t("ws.word")}
          </b>
        )}
        {count && !count.ok && (
          <Pill tone="warn" testId={`wse-pycount-${i}`}>
            {t("zh.count", { s: count.s, h: count.h })}
          </Pill>
        )}
        {w.example_en.trim() && w.en.trim() && !exampleHasWord(w, target) && (
          <Pill tone="warn" testId={`wse-noword-${i}`}>
            {t("ws.exampleNoWord")}
          </Pill>
        )}
        {editable && (
          <>
            <Btn size="xs" kind="ghost" icon="up" aria={t("ct.itemUp", { n: num })} disabled={i === 0} onClick={() => onMove(-1)} testId={`wse-up-${i}`} />
            <Btn size="xs" kind="ghost" icon="down" aria={t("ct.itemDown", { n: num })} disabled={i === n - 1} onClick={() => onMove(1)} testId={`wse-down-${i}`} />
            <Btn size="xs" kind="ghost" icon="x" aria={t("ws.removeWord", { n: num, w: w.en || "—" })} onClick={onRemove} testId={`wse-rm-${i}`} />
          </>
        )}
      </div>
      {zh ? (
        <div className="ws-cells ws-cells-zh">
          <Cell path={`${path}.en`} label={t("ws.col.en")} num={num} value={w.en} max={WORD_SET.enMax} lang="zh-Hans" onChange={setEn} testId={`wse-en-${i}`} />
          <Cell path={`${path}.pinyin`} label={t("wsz.pinyin")} num={num} value={w.pinyin ?? ""} max={240} lang={PINYIN_LANG} onChange={setPinyin} testId={`wse-py-${i}`} />
          <PosCell path={`${path}.part_of_speech`} num={num} value={w.part_of_speech} onChange={(v) => setWord((x) => ({ ...x, part_of_speech: v }))} testId={`wse-pos-${i}`} />
          {w.forms.length > 0 ? (
            <FormsCell path={`${path}.forms`} num={num} values={w.forms} required={false} onChange={(v) => setWord((x) => ({ ...x, forms: v }))} testId={`wse-forms-${i}`} />
          ) : (
            <div className="ws-cell" data-path={`${path}.forms`}>
              <span className="ws-cell-l">{t("ws.col.forms")}</span>
              <span className="xs muted ws-noforms">{t("wsz.noForms")}</span>
            </div>
          )}
          <Cell path={`${path}.gloss.${lang}`} label={t("ws.col.gloss")} num={num} value={w.gloss[lang]} max={WORD_SET.glossMax} lang={lang === "uz" ? "uz-Latn" : "ru"} tag={lang} reference={ref(w.gloss)} onChange={(v) => setWord((x) => ({ ...x, gloss: { ...x.gloss, [lang]: v } }))} testId={`wse-gloss-${i}`} />
          <Cell path={`${path}.word_id`} label={t("ws.col.id")} num={num} value={w.word_id} max={64} mono lang="en" readOnly={locked} title={locked ? t("ws.idLocked") : t("wsz.idHint")} onChange={(v) => setWord((x) => ({ ...x, word_id: v.toLowerCase() }))} testId={`wse-id-${i}`} />
          <Cell className="wide" path={`${path}.example_en`} label={t("ws.col.example")} num={num} value={w.example_en} max={WORD_SET.exampleMax} lang="zh-Hans" onChange={(v) => setWord((x) => ({ ...x, example_en: v }))} testId={`wse-ex-${i}`} />
          <Cell className="wide" path={`${path}.example_pinyin`} label={t("wsz.examplePinyin")} num={num} value={w.example_pinyin ?? ""} max={1000} lang={PINYIN_LANG} onChange={(v) => setWord((x) => ({ ...x, example_pinyin: v.trim() ? v : null }))} testId={`wse-expy-${i}`} />
          <TokensField className="ws-cell wide" path={`${path}.example_tokens`} text={w.example_en} value={w.example_tokens} onChange={(v) => setWord((x) => ({ ...x, example_tokens: v }))} testId={`wse-tok-${i}`} />
          <Cell className="wide" path={`${path}.example_gloss.${lang}`} label={t("ws.col.exampleGloss")} num={num} value={w.example_gloss[lang]} max={WORD_SET.exampleGlossMax} lang={lang === "uz" ? "uz-Latn" : "ru"} tag={lang} reference={ref(w.example_gloss)} onChange={(v) => setWord((x) => ({ ...x, example_gloss: { ...x.example_gloss, [lang]: v } }))} testId={`wse-exgl-${i}`} />
        </div>
      ) : (
        <div className={cx("ws-cells", uz && "ws-cells-uz")}>
          <Cell path={`${path}.en`} label={t("ws.col.en")} num={num} value={w.en} max={WORD_SET.enMax} lang={uz ? UZ_LANG_TAG : "en"} learn={uz} onChange={setEn} testId={`wse-en-${i}`} />
          <PosCell path={`${path}.part_of_speech`} num={num} value={w.part_of_speech} onChange={(v) => setWord((x) => ({ ...x, part_of_speech: v }))} testId={`wse-pos-${i}`} />
          <FormsCell path={`${path}.forms`} num={num} values={w.forms} required={irregular} lang={uz ? UZ_LANG_TAG : "en"} learn={uz} hint={formsHint ? t(`uzw.forms.${formsHint}` as MessageKey) : undefined} onChange={(v) => setWord((x) => ({ ...x, forms: v }))} testId={`wse-forms-${i}`} />
          <Cell path={`${path}.gloss.${lang}`} label={t("ws.col.gloss")} num={num} value={w.gloss[lang]} max={WORD_SET.glossMax} lang={lang === "uz" ? "uz-Latn" : "ru"} tag={lang} reference={ref(w.gloss)} onChange={(v) => setWord((x) => ({ ...x, gloss: { ...x.gloss, [lang]: v } }))} testId={`wse-gloss-${i}`} />
          <Cell path={`${path}.word_id`} label={t("ws.col.id")} num={num} value={w.word_id} max={64} mono lang="en" readOnly={locked} title={locked ? t("ws.idLocked") : t("ws.idHint")} onChange={(v) => setWord((x) => ({ ...x, word_id: v.toLowerCase() }))} testId={`wse-id-${i}`} />
          <Cell className="wide" path={`${path}.example_en`} label={t("ws.col.example")} num={num} value={w.example_en} max={WORD_SET.exampleMax} lang={uz ? UZ_LANG_TAG : "en"} learn={uz} onChange={(v) => setWord((x) => ({ ...x, example_en: v }))} testId={`wse-ex-${i}`} />
          <Cell className="wide" path={`${path}.example_gloss.${lang}`} label={t("ws.col.exampleGloss")} num={num} value={w.example_gloss[lang]} max={WORD_SET.exampleGlossMax} lang={lang === "uz" ? "uz-Latn" : "ru"} tag={lang} reference={ref(w.example_gloss)} onChange={(v) => setWord((x) => ({ ...x, example_gloss: { ...x.example_gloss, [lang]: v } }))} testId={`wse-exgl-${i}`} />
        </div>
      )}
    </li>
  );
}

/** A labelled input of the word table: `data-path` of the catalog, its issues under it, a counter of the limit. */
function Cell({ path, label, num, value, onChange, max, lang, mono, tag, reference, readOnly, title, className, testId, learn }: { path: string; label: string; num: number; value: string; onChange: (v: string) => void; max: number; lang: string; mono?: boolean; tag?: UiLang; reference?: string; readOnly?: boolean; title?: string; className?: string; testId?: string; learn?: boolean }) {
  const { t } = useI18n();
  const { editable, issues, tried } = useEd();
  const id = fieldId(path);
  const has = (issues[path]?.length ?? 0) > 0;
  const missing = !!tag && !value.trim() && (tried || !!reference?.trim());
  const over = value.length > max;
  const tag2 = (l: UiLang | undefined) => (l === "ru" ? "uz-Latn" : "ru");
  return (
    <div className={cx("ws-cell", className, missing && "is-missing")} data-path={path}>
      <label htmlFor={id} className="ws-cell-l">
        {label}
        {tag && <span className="lang-tag">{tag.toUpperCase()}</span>}
        {over && <span className="counter is-over">{value.length}/{max}</span>}
      </label>
      <input
        id={id}
        className={cx("input", mono && "mono", (has || over || missing) && "is-invalid")}
        value={value}
        lang={lang}
        disabled={!editable}
        readOnly={readOnly}
        title={title}
        maxLength={max + 200}
        spellCheck={mono || learn ? false : undefined}
        autoComplete={learn ? "off" : undefined}
        aria-label={t("ws.cellAria", { x: label, n: num })}
        aria-invalid={has || over || missing || undefined}
        aria-describedby={[has ? `${id}-err` : null, learn ? `${id}-uz` : null].filter(Boolean).join(" ") || undefined}
        data-path={path}
        data-missing={missing ? "true" : undefined}
        data-testid={testId}
        onChange={(e) => onChange(e.target.value)}
      />
      {reference?.trim() ? (
        <span className="loc-ref" lang={tag2(tag)}>
          <b>{tag === "ru" ? "UZ" : "RU"}</b> {reference}
        </span>
      ) : null}
      {learn && <UzLive id={`${id}-uz`} value={value} onFix={onChange} editable={editable && !readOnly} testId={testId ? `${testId}-uz` : undefined} compact />}
      <PathIssues path={path} />
    </div>
  );
}

function PosCell({ path, num, value, onChange, testId }: { path: string; num: number; value: PartOfSpeech; onChange: (v: PartOfSpeech) => void; testId?: string }) {
  const { t } = useI18n();
  const { editable, issues } = useEd();
  const id = fieldId(path);
  const has = (issues[path]?.length ?? 0) > 0;
  const label = t("ws.col.pos");
  return (
    <div className="ws-cell" data-path={path}>
      <label htmlFor={id} className="ws-cell-l">
        {label}
      </label>
      <select id={id} className={cx("select", "wide", has && "is-invalid")} value={value} disabled={!editable} aria-label={t("ws.cellAria", { x: label, n: num })} aria-invalid={has || undefined} aria-describedby={has ? `${id}-err` : undefined} data-path={path} data-testid={testId} onChange={(e) => onChange(e.target.value as PartOfSpeech)}>
        {PARTS_OF_SPEECH.map((x) => (
          <option key={x} value={x}>
            {t(`pos.${x}` as MessageKey)}
          </option>
        ))}
      </select>
      <PathIssues path={path} />
    </div>
  );
}

/** Forms of a word: «went, gone» while typing (commas kept), the list on every change. */
function FormsCell({ path, num, values, onChange, required, testId, lang = "en", learn, hint }: { path: string; num: number; values: readonly string[]; onChange: (v: string[]) => void; required: boolean; testId?: string; lang?: string; learn?: boolean; hint?: string }) {
  const { t } = useI18n();
  const { editable, issues } = useEd();
  const [text, setText] = useState<string | null>(null);
  const id = fieldId(path);
  const mine = Object.entries(issues).filter(([k]) => k === path || k.startsWith(`${path}[`));
  const has = mine.length > 0;
  const label = t("ws.col.forms");
  const joined = values.join(", ");
  return (
    <div className="ws-cell" data-path={path}>
      <label htmlFor={id} className={cx("ws-cell-l", required && "req")}>
        {label}
      </label>
      <input
        id={id}
        className={cx("input", has && "is-invalid")}
        value={text ?? joined}
        lang={lang}
        placeholder={learn ? t("uzw.formsPh") : t("ws.formsPh")}
        disabled={!editable}
        spellCheck={learn ? false : undefined}
        aria-label={t("ws.cellAria", { x: label, n: num })}
        aria-invalid={has || undefined}
        aria-describedby={[has ? `${id}-err` : null, hint ? `${id}-hint` : null, learn ? `${id}-uz` : null].filter(Boolean).join(" ") || undefined}
        data-path={path}
        data-testid={testId}
        onFocus={() => setText(values.join(", "))}
        onBlur={() => setText(null)}
        onChange={(e) => {
          setText(e.target.value);
          onChange(splitForms(e.target.value));
        }}
      />
      {hint && (
        <span className="hint xs" id={`${id}-hint`} data-testid={testId ? `${testId}-hint` : undefined}>
          {hint}
        </span>
      )}
      {learn && <UzLive id={`${id}-uz`} value={joined} onFix={(v) => (setText(null), onChange(splitForms(v)))} editable={editable} testId={testId ? `${testId}-uz` : undefined} compact />}
      <PathIssues path={path} />
      {values.map((_, j) => (
        <PathIssues key={j} path={`${path}[${j}]`} />
      ))}
    </div>
  );
}

/* ---------------------------------------------------------------- learner preview (as the Mini App draws it) */

export function WordSetPreview({ payload: p, target = "en", locales = LOCALES_ALL }: { payload: P; target?: TargetLang; locales?: readonly UiLang[] }) {
  const { t } = useI18n();
  const topicLabel = useTopicLabel();
  const [lang, setLang] = useState<UiLang>("ru");
  const [dark, setDark] = useState(false);
  const [at, setAt] = useState(0);
  const n = p.words.length;
  const idx = Math.min(at, Math.max(0, n - 1));
  const w = p.words[idx];
  const kind = p.category === "pos" ? (p.part_of_speech ? t(`pos.${p.part_of_speech}` as MessageKey) : "—") : p.topic ? topicLabel(p.topic) : "—";
  return (
    <div className="stack sm ws-pv" data-testid="wse-preview">
      <div className="row between">
        <span className="field-label">{t("ws.pvT")}</span>
        <PreviewControls lang={lang} setLang={setLang} dark={dark} setDark={setDark} />
      </div>
      <div className="ws-pv-row">
        <div className="stack sm">
          <span className="xs muted">
            {t("ws.pvSet")} · {t(`wcat.${p.category}`)} · {kind}
          </span>
          <Phone dark={dark} label={t("ws.pvSetLabel", { l: lang.toUpperCase() })} testId="wse-phone-set">
            <div className="mx-lesson" lang={lang === "uz" ? "uz-Latn" : "ru"}>
              <div className="mx-cap">{lt(lang, p.category === "pos" ? "wsl.cat.pos" : "wsl.cat.topic")}</div>
              <div className="mx-card ws-pv-card" data-testid="wse-pv-set">
                <div className="mx-row start">
                  <span className="mx-ic ws-pv-ic" title={t(`wicon.${p.icon}` as MessageKey)} aria-hidden="true">
                    {(p.icon[0] ?? "?").toUpperCase()}
                  </span>
                  <span className="grow">
                    <LocText value={p.title} lang={lang} locales={locales} className="mx-t block" />
                    <span className="mx-sub">
                      {lt(lang, "ls.level", { l: p.level })} · {ltn(lang, "wsl.words", n)}
                    </span>
                  </span>
                </div>
                <LocText value={p.description} lang={lang} locales={locales} className="mx-text" />
                <div className="mx-duo">
                  <span className="mx-btn">{lt(lang, "wsl.learn5")}</span>
                  <span className="mx-btn sec">{lt(lang, "wsl.learn10")}</span>
                </div>
              </div>
              <ul className="ws-pv-list">
                {p.words.slice(0, 8).map((x, j) => (
                  <li key={j}>
                    {target === "zh" ? (
                      <>
                        <b lang="zh-Hans">{x.en || "—"}</b>{" "}
                        {x.pinyin && (
                          <span className="zh-py-line" lang={PINYIN_LANG}>
                            {x.pinyin}
                          </span>
                        )}
                      </>
                    ) : (
                      <b lang={target === "uz" ? UZ_LANG_TAG : "en"}>{x.en || "—"}</b>
                    )}{" "}
                    <LocText value={x.gloss} lang={lang} locales={locales} className="mx-text" />
                  </li>
                ))}
              </ul>
              {n > 8 && <div className="mx-sub">+{n - 8}</div>}
            </div>
          </Phone>
        </div>
        <div className="stack sm">
          <div className="row nowrap-row ws-pv-nav">
            <Btn size="xs" icon="chevL" aria={t("ws.pvPrev")} disabled={idx <= 0} onClick={() => setAt(idx - 1)} testId="wse-pv-prev" />
            <span className="small" data-testid="wse-pv-pos">
              {n ? t("ws.pvWord", { n: idx + 1, m: n }) : t("ws.noWords")}
            </span>
            <Btn size="xs" icon="chevR" aria={t("ws.pvNext")} disabled={idx >= n - 1} onClick={() => setAt(idx + 1)} testId="wse-pv-next" />
          </div>
          <Phone dark={dark} label={t("ws.pvWordLabel", { l: lang.toUpperCase() })} testId="wse-phone-word">
            {w ? (
              <div className="mx-lesson ws-pv-word" lang={lang === "uz" ? "uz-Latn" : "ru"} data-testid="wse-pv-card">
                <div className="mx-cap">{lt(lang, "wsl.cap")}</div>
                {target === "zh" ? (
                  <HanziPinyin hz={w.en} py={w.pinyin} className="ws-pv-en ws-pv-zh" testId="wse-pv-en" />
                ) : (
                  <div className="ws-pv-en" lang={target === "uz" ? UZ_LANG_TAG : "en"} data-testid="wse-pv-en">
                    {w.en || "—"}
                  </div>
                )}
                <span className="mx-pill ws-pv-listen">
                  <Icon name="play" /> {lt(lang, "wsl.listen")}
                </span>
                <LocText value={w.gloss} lang={lang} locales={locales} className="ws-pv-gloss" />
                {w.forms.length > 0 && (
                  <div className="mx-sub" data-testid="wse-pv-forms">
                    {lt(lang, "wsl.forms")}: <span lang={target === "uz" ? UZ_LANG_TAG : "en"}>{w.forms.join(" · ")}</span>
                  </div>
                )}
                <div className="mx-ex">
                  {target === "zh" ? <HanziPinyin hz={w.example_en} py={w.example_pinyin} className="block" testId="wse-pv-ex" /> : <b lang={target === "uz" ? UZ_LANG_TAG : "en"}>{w.example_en || "—"}</b>}
                  <LocText value={w.example_gloss} lang={lang} locales={locales} className="mx-text block" />
                </div>
                <div className="mx-duo">
                  <span className="mx-btn">{lt(lang, "wsl.got")}</span>
                  <span className="mx-btn sec">{lt(lang, "wsl.known")}</span>
                </div>
              </div>
            ) : (
              <div className="mx-lesson">
                <span className="pv-empty">{lt(lang, "empty")}</span>
              </div>
            )}
          </Phone>
        </div>
      </div>
      <p className="xs muted">{t("ws.pvNote")}</p>
    </div>
  );
}
