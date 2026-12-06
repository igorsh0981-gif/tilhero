import type { LessonStep } from "@tilhero/contracts/bff";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { errorText } from "../../api/errors";
import { splitGap } from "../../domain/diagnostics";
import {
  itemAnswer,
  itemKind,
  type Draft,
  type ExplanationStep,
  type ItemStep,
  type ListenStep,
  type OpenAnswerStep,
  type RoleplayEndStep,
} from "../../domain/lessons";
import { byTarget, useI18n, type Lang, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { useDelayedFlag } from "../../state/hooks";
import {
  haptic,
  playSpeech,
  playUrl,
  preloadAudio,
  prefetchSpeech,
  SpeechUnavailableError,
  stopSpeech,
  type EnVariant,
  type PreloadedFile,
} from "../../tg";
import { tilesAnswer, tilesStart, type Tiles } from "../../domain/memory";
import { optionVerdicts, pairsAnswer, pairsStart, practiceKind, type PairsState } from "../../domain/micro";
import { Icon } from "../../ui/Icon";
import { Btn, Chip, cx, HERO, Hero, Opt, Pill } from "../../ui/kit";
import { OrderWords } from "../diagnostics/ItemView";
import { SpeakButton, TileBoard } from "../memory/parts";
import { ListenPrompt, PairsBoard } from "./microSteps";
import { PINYIN_OPTION_ITEMS, pinyinShown, targetOf, textLangOf, voiceOf, type Target } from "../../domain/zh";
import { Py, Tl, useShowPinyin } from "../../ui/zh";
import type { PlayerApi } from "./usePlayer";
import { LatinHint, notLatin, UZ_FIELD, UzKeys } from "../../ui/uz";
import { Lc } from "../../ui/lc";

/** The length limit of a typed gap. */
const GAP_MAX = 60;

export interface StepProps<S extends LessonStep> {
  api: PlayerApi;
  step: S;
  kid: boolean;
  /** plaques above the step (simplified mode, notes) */
  top: ReactNode;
  /** the error line of the last action, with «Отправить ещё раз» for a lost answer */
  error: ReactNode;
}

/** A step: the scrolling body and the pinned actions under it (always reachable on a small phone). */
export function StepFrame(props: { top: ReactNode; error: ReactNode; foot: ReactNode; children: ReactNode; testId?: string }) {
  return (
    <>
      <main className="scroll lp-main" data-testid={props.testId}>
        <div className="pad stack">
          {props.top}
          {props.children}
        </div>
      </main>
      {props.foot || props.error ? (
        <div className="foot lp-foot">
          {props.error}
          {props.foot}
        </div>
      ) : null}
    </>
  );
}

const busy = (api: PlayerApi) => api.st.phase === "sending" || api.st.phase === "finishing" || api.st.phase === "loading";

/* ---------------------------------------------------------------- notice */
export function NoticeView({ api, step, top, error }: StepProps<Extract<LessonStep, { type: "notice" }>>) {
  const { t } = useI18n();
  return (
    <StepFrame top={top} error={error} testId="pl-notice" foot={<Btn busy={busy(api)} onClick={() => void api.answer({})} data-testid="pl-next">{t("pl.next")}</Btn>}>
      <div className="card pen notice">
        <Icon name="info" size={20} />
        <p className="sub ink"><Lc v={step.text} /></p>
      </div>
    </StepFrame>
  );
}

/* ---------------------------------------------------------------- explanation */
export function ExplanationView({ api, step, top, error }: StepProps<ExplanationStep>) {
  const { t } = useI18n();
  // the explanation step has no `lang` (classic lessons are English; Chinese is always a short lesson, К20)
  const zt = targetOf(api.st.session?.lang);
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set());
  const [word, setWord] = useState<number | null>(null);
  const [asking, setAsking] = useState(false);
  const toggle = (i: number) =>
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  const simpler = async () => {
    setAsking(true);
    try {
      await api.simpler();
      haptic.selection();
    } finally {
      setAsking(false);
    }
  };
  const kw = word !== null ? step.key_words[word] : null;
  return (
    <StepFrame
      top={top}
      error={error}
      testId="pl-explanation"
      foot={
        <div className={step.can_simplify ? "duo" : undefined}>
          {step.can_simplify ? (
            <Btn variant="secondary" busy={asking} disabled={busy(api)} onClick={() => void simpler()} data-testid="pl-simpler">
              {api.st.simpler.length ? t("pl.ex.simplerAgain") : t("pl.ex.simpler")}
            </Btn>
          ) : null}
          <Btn busy={api.st.phase === "sending"} disabled={asking} onClick={() => void api.answer({})} data-testid="pl-next">
            {t("pl.ex.got")}
          </Btn>
        </div>
      }
    >
      <p className="lp-rule" data-testid="pl-rule"><Lc v={step.instructions} /></p>
      {step.examples.length ? (
        <section className="stack tight" aria-labelledby="pl-ex-h">
          <h2 className="sec" id="pl-ex-h">{t("pl.ex.examples")}</h2>
          <p className="sub small">{t("pl.ex.tapHint")}</p>
          <div className="card" data-testid="pl-examples">
            {step.examples.map((e, i) => (
              <button type="button" key={i} className="ex-row" onClick={() => toggle(i)} aria-expanded={open.has(i)} data-testid={`pl-ex-${i}`}>
                <span className="en" lang={textLangOf(zt)}>{e.en}</span>
                {open.has(i) ? <span className="gloss" data-testid={`pl-ex-gloss-${i}`}><Lc v={e.gloss} /></span> : null}
              </button>
            ))}
          </div>
        </section>
      ) : null}
      {step.key_words.length ? (
        <section className="stack tight" aria-labelledby="pl-kw-h">
          <h2 className="sec" id="pl-kw-h">{t("pl.ex.words")}</h2>
          <div className="chips" lang={textLangOf(zt)}>
            {step.key_words.map((k, i) => (
              <Chip key={i} on={word === i} label={k.en} onClick={() => setWord(word === i ? null : i)} />
            ))}
          </div>
          {kw ? (
            <div className="card kw-gloss" data-testid="pl-kw">
              <b lang={textLangOf(zt)}>{kw.en}</b>
              <span className="sub ink"><Lc v={kw.gloss} /></span>
              <span className="sub" lang={textLangOf(zt)}>{kw.example_en}</span>
            </div>
          ) : null}
        </section>
      ) : null}
      {api.st.simpler.map((s, i) => (
        <div className="card pen simpler" key={i} data-testid="pl-simpler-card">
          <span className="cap">
            {t("pl.ex.simplerTitle")} · {t(`pl.ex.source.${s.source}` as MessageKey)}
          </span>
          {s.explanation ? <p className="sub ink"><Lc v={s.explanation} /></p> : null}
          <b><Tl text={s.example_en} target={zt} pinyin={s.example_pinyin} /></b>
          <span className="sub"><Lc v={s.example_gloss} /></span>
        </div>
      ))}
    </StepFrame>
  );
}

/* ---------------------------------------------------------------- item */
export function ItemView({ api, step, kid, top, error }: StepProps<ItemStep>) {
  const { t, lang } = useI18n();
  const [draft, setDraft] = useState<Draft>(null);
  const [pairs, setPairs] = useState<PairsState>(pairsStart);
  const [tiles, setTiles] = useState<Tiles>(tilesStart);
  const [asking, setAsking] = useState(false);
  const it = step.item;
  // sprint 10: the language of the item (zh — characters, pinyin by the switch; the easy mode shows pinyin always)
  const zt = targetOf(it.lang);
  const [pyPref] = useShowPinyin();
  const easy = it.easy && !step.graded_later;
  // sprint 9: the practice items of a short lesson (choice of the meaning / the English word, «послушай», pairs, assembly)
  const practice = practiceKind(it);
  const kind = itemKind(it.item_type, it.options);
  const checked = api.st.checked?.stepId === step.step_id ? api.st.checked : null;
  const assembled = tilesAnswer(tiles, it.options.length);
  const body =
    practice === "pairs"
      ? pairsAnswer(pairs, it.pairs?.left.length ?? 0)
      : practice === "assemble"
        ? assembled?.order
          ? { answer: assembled.order.map((i) => it.options[i] ?? "") }
          : null
        : itemAnswer(draft);
  const locked = !!checked || busy(api);
  const gapRef = useRef<HTMLInputElement>(null);
  // sprint 11 (К8): a gap of Uzbek typed in Cyrillic — the hint and no «Ответить» (the server would not accept the script)
  const latinOff = zt === "uz" && kind === "gap" && typeof draft === "string" && notLatin(draft);
  const gap = splitGap(it.prompt_en);
  const qId = `pl-q-${step.step_id}`;
  const hint = async () => {
    setAsking(true);
    try {
      await api.hint();
    } finally {
      setAsking(false);
    }
  };
  const answerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!checked) return;
    haptic.notify(checked.feedback.correct ? "success" : "warning");
    // the verdict is pinned above «Дальше»; the right option (or the list of the right pairs) comes into view too
    const el = answerRef.current?.querySelector<HTMLElement>('[data-verdict="right"], [data-testid="pl-pairs-right"]');
    el?.scrollIntoView?.({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
  }, [checked]);
  const chosen = kind === "choice" ? (typeof draft === "number" ? draft : null) : kind === "gapChoice" && typeof draft === "string" ? it.options.indexOf(draft) : null;
  const verdicts = optionVerdicts(it.options, chosen, checked ? checked.feedback : null);

  const foot = checked ? (
    <>
      <div className={cx("lp-verdict", checked.feedback.correct ? "ok" : "no")} role="status" data-testid="pl-feedback">
        <Icon name={checked.feedback.correct ? "check" : "info"} size={20} />
        <p>
          <b>{checked.feedback.correct ? t("pl.item.correct") : t("pl.item.wrong")}</b>
          {/* pairs: the right pairs are listed under the board */}
          {!checked.feedback.correct && checked.feedback.correct_answer && practice !== "pairs" ? (
            <>
              {" · "}
              <span data-testid="pl-right-answer">
                <WithText template={t("pl.item.rightIs", { a: SLOT })}>
                  <span lang={answerLang(it.item_type, zt, lang)}>{checked.feedback.correct_answer}</span>
                </WithText>
              </span>
            </>
          ) : null}
        </p>
      </div>
      <Btn onClick={api.advance} data-testid="pl-next">{t("pl.next")}</Btn>
    </>
  ) : (
    <div className="dx-actions">
      <Btn variant="secondary" disabled={busy(api)} onClick={() => void api.answer({ dont_know: true })} data-testid="pl-dont-know">
        {t("pl.item.dontKnow")}
      </Btn>
      <Btn busy={api.st.phase === "sending"} disabled={!body || latinOff} onClick={() => body && !latinOff && void api.answer(body)} data-testid="pl-answer">
        {t("pl.item.answer")}
      </Btn>
    </div>
  );

  return (
    <StepFrame top={top} error={error} foot={foot} testId={`pl-item-${it.item_type}`}>
      {step.graded_later ? (
        <div className="card notice" data-testid="pl-graded">
          <Icon name="shield" size={20} />
          <p className="sub ink">{t("pl.item.graded")}</p>
        </div>
      ) : null}
      {/* sprint 9: the easy mode of this item — one block: what is easier and its hint (shown at once, not counted) */}
      {it.easy && !step.graded_later ? (
        <div className="card pen notice lp-easy" role="note" data-testid="pl-easy">
          <Icon name="spark" size={20} />
          <div className="stack tight">
            <b className="lp-easy-t">{t("mc.easy")}</b>
            {it.auto_hint && !checked ? <p className="sub ink" data-testid="pl-auto-hint"><Lc v={it.auto_hint} /></p> : null}
          </div>
        </div>
      ) : null}
      <p className="lp-instr"><Lc v={it.instruction} /></p>
      {practice === "listen" && it.speech_text ? <ListenPrompt text={it.speech_text} kid={kid} voice={voiceOf(zt)} target={zt} /> : null}
      {it.prompt_en ? (
        <div className="hrow lp-qrow">
          <h2 className="lp-q" id={qId} data-testid="pl-prompt">
            <Tl text={it.prompt_en} target={zt} pinyin={it.prompt_pinyin} easy={easy} testId="pl-prompt-text">
              {gap ? (
                <>
                  {gap[0]}
                  <span className="gap" role="img" aria-label={t("dx.gap")}>…</span>
                  {gap[1]}
                </>
              ) : (
                it.prompt_en
              )}
            </Tl>
          </h2>
          {it.item_type === "meaning_choice" && !gap ? <SpeakButton text={it.prompt_en} voice={voiceOf(zt)} kid={kid} label={t("mc.listen")} testId="pl-speak-prompt" /> : null}
        </div>
      ) : zt === "zh" && pinyinShown(it.prompt_pinyin, pyPref, easy) ? (
        // sprint 10: «Выберите иероглифы» — the translation is in the instruction, the pinyin of the answer by the switch
        <h2 className="lp-q" id={qId} data-testid="pl-prompt">
          <Py text={it.prompt_pinyin} />
        </h2>
      ) : (
        <span className="sr" id={qId}><Lc v={it.instruction} /></span>
      )}
      {it.auto_hint && !checked && !(it.easy && !step.graded_later) ? (
        <div className="card pen notice" role="note" data-testid="pl-auto-hint">
          <Icon name="spark" size={20} />
          <p className="sub ink"><Lc v={it.auto_hint} /></p>
        </div>
      ) : null}
      {practice === "pairs" && it.pairs ? (
        <div ref={answerRef}>
          <PairsBoard pairs={it.pairs} state={pairs} onChange={setPairs} locked={locked} checked={checked ? checked.feedback : null} target={zt} easy={easy} />
        </div>
      ) : practice === "assemble" ? (
        <TileBoard
          tiles={it.options}
          state={tiles}
          onChange={setTiles}
          locked={locked}
          label={t("mc.assemble.line")}
          idPrefix="pl"
          target={zt}
          pinyin={it.options_pinyin && pinyinShown("x", pyPref, easy) ? it.options_pinyin : null}
        />
      ) : kind === "choice" || kind === "gapChoice" ? (
        <div
          ref={answerRef}
          className={cx("opts", optionsLang(it.item_type, zt) === "zh-Hans" && "zh", optionsLang(it.item_type, zt) === "zh-Latn-pinyin" && "py")}
          role="group"
          aria-labelledby={qId}
          lang={optionsLang(it.item_type, zt, lang)}
        >
          {it.options.map((o, i) => {
            const value = kind === "choice" ? i : o;
            const v = verdicts[i];
            const py = it.options_pinyin?.[i] ?? null;
            return (
              <Opt
                key={i}
                on={draft === value}
                title={zt === "zh" && optionsLang(it.item_type, zt) === "zh-Hans" ? <Tl text={o} target="zh" pinyin={py} easy={easy} /> : o}
                onClick={() => setDraft(value)}
                disabled={locked}
                verdict={v ? { kind: v, label: t(v === "right" ? "mc.opt.right" : kid ? "mc.opt.wrongKid" : "mc.opt.wrong"), lang } : null}
                testId={`pl-opt-${i}`}
              />
            );
          })}
        </div>
      ) : kind === "gap" ? (
        <div>
          <label className="lb" htmlFor={`${qId}-in`}>{t("pl.item.gapLabel")}</label>
          <input
            ref={gapRef}
            id={`${qId}-in`}
            className="inp"
            lang={textLangOf(zt)}
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            autoCorrect={zt === "uz" ? "off" : undefined}
            maxLength={GAP_MAX}
            placeholder={t("pl.item.gapPlaceholder")}
            value={typeof draft === "string" ? draft : ""}
            onChange={(e) => setDraft(e.target.value)}
            disabled={locked}
            aria-invalid={latinOff || undefined}
            aria-describedby={latinOff ? `${qId}-latin` : undefined}
            data-testid="pl-gap-input"
          />
          {/* sprint 11 (К4): Uzbek — the keys oʻ gʻ ʼ; Cyrillic — «Пишите латиницей» */}
          {zt === "uz" ? <UzKeys field={gapRef} value={typeof draft === "string" ? draft : ""} onChange={setDraft} disabled={locked} maxLength={GAP_MAX} testId="pl-uz-keys" /> : null}
          {latinOff ? <LatinHint id={`${qId}-latin`} /> : null}
        </div>
      ) : (
        <OrderWords options={it.options} lines={kind === "lines"} hint={kind === "lines" ? t("pl.item.linesHint") : undefined} onChange={(a) => setDraft(a)} target={zt} />
      )}
      {!step.graded_later && step.hint_available && !checked ? (
        api.st.hint ? (
          <div className="card warn stack tight" data-testid="pl-hint">
            <p className="sub ink"><Lc v={api.st.hint} /></p>
            <p className="sub small">{t("pl.item.hintNote")}</p>
          </div>
        ) : (
          <Btn variant="link" busy={asking} disabled={busy(api)} onClick={() => void hint()} data-testid="pl-hint-btn">
            <Icon name="spark" size={18} />
            {t("pl.item.hint")}
          </Btn>
        )
      ) : null}
    </StepFrame>
  );
}

/** Sprint 10: the language of the options of an item — characters (zh-Hans), pinyin (tone / reading) or English;
 *  translations (meaning_choice) — the interface language (no attribute). */
export function optionsLang(type: ItemStep["item"]["item_type"], zt: Target, ui: Lang = "ru"): string | undefined {
  if (zt === "zh") {
    if (PINYIN_OPTION_ITEMS.has(type)) return "zh-Latn-pinyin";
    if (type === "meaning_choice" || type === "comprehension" || type === "phrase_meaning" || type === "meaning_check") return undefined;
    return "zh-Hans";
  }
  // sprint 11: Uzbek — the words are Latin (uz-Latn); the translations of ru-uz are Russian in any interface (К5)
  if (zt === "uz") return UZ_TEXT_ITEMS.has(type) ? "uz-Latn" : TRANSLATION_ITEMS.has(type) && ui !== "ru" ? "ru" : undefined;
  return type === "en_choice" || type === "listen_choice" || type === "gap_fill" ? "en" : undefined;
}

/** Sprint 11: the options of these items are words of the studied language; of TRANSLATION_ITEMS — translations. */
const UZ_TEXT_ITEMS: ReadonlySet<string> = new Set(["en_choice", "listen_choice", "gap_fill", "order_words", "assemble"]);
const TRANSLATION_ITEMS: ReadonlySet<string> = new Set(["meaning_choice", "comprehension", "phrase_meaning", "meaning_check"]);

/** The language of the right answer in the verdict: pinyin, characters or English (sprint 11 — Uzbek); translations —
 *  no attribute (Uzbek with the Uzbek interface — `ru`, К5). */
function answerLang(type: ItemStep["item"]["item_type"], zt: Target, ui: Lang = "ru"): string | undefined {
  if (zt === "uz") return TRANSLATION_ITEMS.has(type) ? (ui !== "ru" ? "ru" : undefined) : "uz-Latn";
  if (zt !== "zh") return "en";
  if (PINYIN_OPTION_ITEMS.has(type)) return "zh-Latn-pinyin";
  return type === "meaning_choice" ? undefined : "zh-Hans";
}

/** A marker of the place of a node inside a translated template («Правильно: {a}»). */
export const SLOT = "\u0001";
/** A translated template with a node in place of SLOT (a text in another language keeps its `lang`). */
export function WithText({ template, children }: { template: string; children: ReactNode }) {
  const i = template.indexOf(SLOT);
  if (i < 0) return <>{template}</>;
  return (
    <>
      {template.slice(0, i)}
      {children}
      {template.slice(i + SLOT.length)}
    </>
  );
}

/** The user asked for less motion: scroll at once. */
export const reducedMotion = (): boolean => {
  try {
    return !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
};

/* ---------------------------------------------------------------- listen (media) */
export function ListenView({ api, step, top, error }: StepProps<ListenStep>) {
  const { t } = useI18n();
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set());
  const toggle = (i: number) =>
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  return (
    <StepFrame top={top} error={error} testId="pl-listen" foot={<Btn busy={busy(api)} onClick={() => void api.answer({})} data-testid="pl-next">{t("pl.next")}</Btn>}>
      <h2 className="h2"><Lc v={step.title} /></h2>
      {step.can_listen ? <ListenPlayer step={step} /> : <p className="sub" data-testid="pl-no-listen">{t("pl.ls.cannot")}</p>}
      <section className="stack tight" aria-labelledby="pl-tr">
        <h3 className="sec" id="pl-tr">{t("pl.ls.transcript")}</h3>
        {step.transcript ? (
          <>
            {step.transcript.some((x) => x.gloss) ? <p className="sub small">{t("pl.ls.tapHint")}</p> : null}
            <div className="card" data-testid="pl-transcript">
              {step.transcript.map((line, i) => (
                <button type="button" className="tr" key={i} onClick={() => line.gloss && toggle(i)} aria-expanded={line.gloss ? open.has(i) : undefined} data-testid={`pl-line-${i}`}>
                  <span className="sp" lang="en">{line.speaker}</span>
                  <span className="line-en" lang="en">{line.text_en}</span>
                  {open.has(i) && line.gloss ? <span className="gloss"><Lc v={line.gloss} /></span> : null}
                </button>
              ))}
            </div>
          </>
        ) : (
          <p className="sub">{t("pl.ls.noTranscript")}</p>
        )}
      </section>
    </StepFrame>
  );
}

/**
 * Listening of a media step: the file of the BFF, or without a file the lines one after another as server speech in each
 * speaker's voice (the device voice as a fallback). Everything plays on the shared audio element of tg/tts.ts and is
 * fetched when the step shows: iOS plays only from a tap, so a ready sound starts right in the tap handler and a pending
 * one after the element is unlocked in the tap.
 */
function ListenPlayer({ step }: { step: ListenStep }) {
  const { bff } = useApp();
  const { t, fmt } = useI18n();
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const slow = useDelayedFlag(waiting);
  const [failed, setFailed] = useState<string | null>(null);
  const audioFile = useRef<PreloadedFile | null>(null);
  const signal = useRef({ stopped: false });
  const tts = !step.has_audio && !!step.transcript?.length;
  const lines = useMemo(
    () => (tts && step.transcript ? step.transcript.map((x) => ({ text: x.text_en, variant: (step.voices[x.speaker] ?? "en-GB") as EnVariant })) : []),
    [tts, step],
  );
  useEffect(() => {
    if (step.has_audio) audioFile.current = preloadAudio(() => bff.mediaAudio(step.asset_id), step.asset_id);
    if (lines[0]) void prefetchSpeech(lines[0].text, lines[0].variant);
    return () => {
      signal.current.stopped = true;
      stopSpeech();
      audioFile.current?.dispose();
      audioFile.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!step.has_audio && !tts) return null;
  const stop = () => {
    signal.current.stopped = true;
    stopSpeech();
    setLoading(false);
    setWaiting(false);
    setPlaying(false);
  };
  const playFile = () => {
    const f = (audioFile.current ??= preloadAudio(() => bff.mediaAudio(step.asset_id), step.asset_id));
    const sig = { stopped: false };
    signal.current = sig;
    setLoading(true);
    playUrl(f.src(), {
      onStart: () => {
        if (sig.stopped) return;
        setLoading(false);
        setPlaying(true);
      },
    })
      .catch(() => {
        if (!sig.stopped) setFailed(t("pl.ls.error"));
      })
      .finally(() => {
        if (signal.current !== sig) return;
        setLoading(false);
        setPlaying(false);
      });
  };
  const playLines = () => {
    const sig = { stopped: false };
    signal.current = sig;
    setPlaying(true);
    const run = async () => {
      for (let i = 0; i < lines.length && !sig.stopped; i++) {
        const line = lines[i]!;
        const next = lines[i + 1];
        setWaiting(true);
        await playSpeech(line.text, line.variant, {
          onStart: () => {
            if (sig.stopped) return;
            setWaiting(false);
            if (next) void prefetchSpeech(next.text, next.variant);
          },
        });
      }
    };
    run()
      .catch((e: unknown) => {
        if (sig.stopped) return;
        setFailed(e instanceof SpeechUnavailableError ? t("pl.rp.noVoice") : e instanceof Error && e.name === "ApiError" ? errorText(e, t, fmt.mmss) : t("pl.ls.error"));
      })
      .finally(() => {
        if (signal.current !== sig) return;
        setWaiting(false);
        setPlaying(false);
      });
  };
  /** Synchronous in the tap handler (iOS). */
  const play = () => {
    setFailed(null);
    if (step.has_audio) playFile();
    else playLines();
  };
  return (
    <div className="card stack tight" data-testid="pl-player">
      <Btn variant={playing ? "secondary" : "primary"} busy={loading} onClick={() => (playing ? stop() : play())} data-testid="pl-play">
        <Icon name={playing ? "stop" : "play"} size={18} />
        {playing ? t("pl.ls.stop") : t("pl.ls.play")}
      </Btn>
      {tts ? (
        <p className="sub small tts">
          <Pill tone="warn">{t("pl.ls.tts")}</Pill>
        </p>
      ) : null}
      {slow && playing ? <p className="sub small" role="status" data-testid="pl-loading">{t("sp.loading")}</p> : null}
      {failed ? <p className="sub small" role="status" data-testid="pl-play-failed">{failed}</p> : null}
    </div>
  );
}

/* ---------------------------------------------------------------- open answer */
export function OpenAnswerView({ api, step, kid, top, error }: StepProps<OpenAnswerStep>) {
  const { t } = useI18n();
  const zt = targetOf(api.st.session?.lang);
  const [text, setText] = useState("");
  const value = text.trim();
  const field = useRef<HTMLTextAreaElement>(null);
  // sprint 11 (К8): the answer of Uzbek — Latin only (Cyrillic → the hint, «Отправить» is off; the server: 422 script)
  const latinOff = zt === "uz" && notLatin(text);
  if (kid) {
    // children never send free text (owner's decision): the step is skipped
    return (
      <StepFrame top={top} error={error} testId="pl-open-kid" foot={<Btn busy={busy(api)} onClick={() => void api.answer({ dont_know: true })} data-testid="pl-next">{t("pl.next")}</Btn>}>
        <div className="card pen notice">
          <Icon name="info" size={20} />
          <p className="sub ink">{t("pl.oa.kidSkip")}</p>
        </div>
      </StepFrame>
    );
  }
  return (
    <StepFrame
      top={top}
      error={error}
      testId="pl-open"
      foot={
        <Btn busy={api.st.phase === "sending"} disabled={!value || latinOff} onClick={() => !latinOff && void api.answer({ text: value })} data-testid="pl-open-send">
          {t("pl.oa.send")}
        </Btn>
      }
    >
      <h2 className="lp-q"><Lc v={step.prompt} /></h2>
      <div>
        <label className="lb" htmlFor="pl-open-in">{t(byTarget("pl.oa.label", zt))}</label>
        <textarea
          ref={field}
          id="pl-open-in"
          className="inp"
          lang={textLangOf(zt)}
          {...(zt === "uz" ? UZ_FIELD : {})}
          rows={4}
          maxLength={step.max_length}
          placeholder={t(byTarget("pl.oa.placeholder", zt))}
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={busy(api)}
          aria-invalid={latinOff || undefined}
          aria-describedby={latinOff ? "pl-open-latin" : undefined}
          data-testid="pl-open-input"
        />
        {zt === "uz" ? <UzKeys field={field} value={text} onChange={setText} disabled={busy(api)} maxLength={step.max_length} testId="pl-open-keys" /> : null}
        {latinOff ? <LatinHint id="pl-open-latin" /> : null}
        <p className="rp-count" aria-live="polite">{t("pl.rp.count", { n: text.length, m: step.max_length })}</p>
      </div>
      <p className="sub small">{t("pl.oa.note")}</p>
    </StepFrame>
  );
}

/* ---------------------------------------------------------------- end of the roleplay */
export function RoleplayEndView({ api, step, top, error, chat }: StepProps<RoleplayEndStep> & { chat: ReactNode }) {
  const { t } = useI18n();
  const [retrying, setRetrying] = useState(false);
  const ok = step.outcome !== "fail";
  const retry = async () => {
    setRetrying(true);
    try {
      await api.retryRoleplay();
    } finally {
      setRetrying(false);
    }
  };
  useEffect(() => {
    haptic.notify(ok ? "success" : "warning");
  }, [ok]);
  return (
    <StepFrame
      top={top}
      error={error}
      testId="pl-roleplay-end"
      foot={
        <div className="stack tight">
          {step.can_retry ? (
            <Btn variant="secondary" busy={retrying} disabled={busy(api)} onClick={() => void retry()} data-testid="pl-rp-retry">
              <Icon name="route" size={18} />
              {t("pl.end.retry")}
            </Btn>
          ) : null}
          <Btn busy={api.st.phase === "sending"} disabled={retrying} onClick={() => void api.answer({})} data-testid="pl-next">
            {t("pl.next")}
          </Btn>
        </div>
      }
    >
      {chat}
      <div className={cx("card outcome", ok ? "ok" : "warn")} role="status" data-testid="pl-outcome" data-outcome={step.outcome}>
        <span className={cx("mk", ok ? "ok" : "no")} aria-hidden="true">{step.outcome === "success" ? "✓" : step.outcome === "alt_success" ? "☆" : "↺"}</span>
        <div className="stack tight">
          <b className="h3">{t(`pl.end.${step.outcome}` as MessageKey)}</b>
          <p className="sub ink"><Lc v={step.summary} /></p>
          {step.can_retry ? <p className="sub small">{t("pl.end.retryNote")}</p> : null}
        </div>
      </div>
    </StepFrame>
  );
}

/* ---------------------------------------------------------------- done */
export function DoneView({ api, kid, top, error, onFinish, duel }: StepProps<Extract<LessonStep, { type: "done" }>> & { onFinish: () => void; duel?: boolean }) {
  const { t } = useI18n();
  const finishing = api.st.phase === "finishing";
  return (
    <StepFrame
      top={top}
      error={error}
      testId="pl-done"
      foot={
        <Btn busy={finishing} onClick={onFinish} data-testid="pl-finish">
          {duel ? t("du.done.finish") : t("pl.done.finish")}
        </Btn>
      }
    >
      <div className="stack lp-done center">
        <Hero src={kid ? HERO.myatik : HERO.voltUp} alt="" />
        <h2 className="h1">{duel ? t("du.done.title") : t("pl.done.title")}</h2>
        <p className="sub">{finishing ? t("pl.finishing") : duel ? t(kid ? "du.done.textKid" : "du.done.text") : t("pl.done.text")}</p>
      </div>
    </StepFrame>
  );
}
