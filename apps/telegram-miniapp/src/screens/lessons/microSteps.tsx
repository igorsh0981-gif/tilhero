import type { LessonPart, LessonStep, StepItem } from "@tilhero/contracts/bff";
import { useEffect, useRef, useState } from "react";
import { pairOfLeft, pairOfRight, pairsCorrection, PARTS, pairsTap, type PairsState } from "../../domain/micro";
import { byTarget, useI18n, type MessageKey } from "../../i18n";
import { haptic, playSpeech, stopSpeech } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, cx, HERO, Hero } from "../../ui/kit";
import { ListenAsText, ListenWait, SpeakButton, useListenView } from "../memory/parts";
import { SLOT, StepFrame, WithText, type StepProps } from "./steps";
import { textLangOf, type Target } from "../../domain/zh";
import type { Voice } from "@tilhero/contracts/content";
import { PinyinSwitch, Tl } from "../../ui/zh";
import { hanChars, targetOf, voiceOf } from "../../domain/zh";
import { StrokesButton } from "./StrokesButton";
import { quietSpeechFailure } from "../../state/speechMode";
import { Lc } from "../../ui/lc";

/**
 * Steps of a short lesson (sprint 9, bff.ts «Спринт 9 · поток C»): the introduction of a group of words (a big word,
 * «Послушать», the translation, an example), the tip of the part «Фразы» with «Объясни проще», the pause between the
 * parts («Часть 1 из 3 готова» — «Дальше» / «Позже»), and the pieces of the practice items: «Послушай и выбери» (plays
 * once by itself, again by the button) and «Соедините пары» (two columns, tap-tap, a wrong pair is marked after the
 * check). Big tap targets; a state is told by words and marks, never by colour alone.
 */

const busy = (s: StepProps<LessonStep>["api"]) => s.st.phase === "sending" || s.st.phase === "finishing" || s.st.phase === "loading";
export const partName = (t: (k: MessageKey) => string, p: LessonPart): string => t(`mc.part.${p}` as MessageKey);

/* ---------------------------------------------------------------- word introduction */
export function WordIntroView({ api, step, kid, top, error }: StepProps<Extract<LessonStep, { type: "word_intro" }>>) {
  const { t } = useI18n();
  // sprint 10: Chinese — the characters with pinyin (by the switch), the voice zh-CN, «Как пишется»
  const zt = targetOf(step.lang);
  return (
    <StepFrame
      top={top}
      error={error}
      testId="pl-word-intro"
      foot={<Btn busy={api.st.phase === "sending"} disabled={busy(api) && api.st.phase !== "sending"} onClick={() => void api.answer({})} data-testid="pl-next">{t("mc.intro.next")}</Btn>}
    >
      <div className="stack tight">
        <div className="hrow between">
          <span className="cap">{step.groups > 1 ? t("mc.intro.cap", { n: step.group, m: step.groups }) : t("mc.intro.capOne")}</span>
          {zt === "zh" ? <PinyinSwitch compact /> : null}
        </div>
        <p className="sub small">{t("mc.intro.note")}</p>
      </div>
      <ul className="wi-list" data-testid="pl-words">
        {step.words.map((w) => (
          <li className="card wi-word" key={w.word_id} data-testid={`pl-word-${w.word_id}`}>
            <div className="wi-head">
              <b className="wi-en">
                <Tl text={w.en} target={zt} pinyin={w.pinyin} testId={`pl-word-text-${w.word_id}`} />
              </b>
              <span className="hrow">
                <SpeakButton text={w.speech_text} voice={voiceOf(zt)} kid={kid} label={t("mc.listen")} ariaLabel={t("mc.listenWord", { w: w.en })} testId={`pl-speak-${w.word_id}`} />
                {zt === "zh" ? (
                  <StrokesButton word={w.en} pinyin={w.pinyin ?? null} chars={w.strokes?.length ? w.strokes : hanChars(w.en)} testId={`pl-strokes-${w.word_id}`} />
                ) : null}
              </span>
            </div>
            <span className="wi-gloss"><Lc v={w.gloss} /></span>
            {w.example_en ? (
              <span className="wi-ex">
                <Tl text={w.example_en} target={zt} pinyin={w.example_pinyin} />
                {w.example_gloss ? <span className="sub small"><Lc v={w.example_gloss} /></span> : null}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </StepFrame>
  );
}

/* ---------------------------------------------------------------- tip of the part «Фразы» */
export function TipView({ api, step, top, error }: StepProps<Extract<LessonStep, { type: "tip" }>>) {
  const { t } = useI18n();
  const zt = targetOf(step.lang);
  const [asking, setAsking] = useState(false);
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set());
  const simpler = async () => {
    setAsking(true);
    try {
      await api.simpler();
      haptic.selection();
    } finally {
      setAsking(false);
    }
  };
  return (
    <StepFrame
      top={top}
      error={error}
      testId="pl-tip"
      foot={
        <div className={step.can_simplify ? "duo" : undefined}>
          {step.can_simplify ? (
            <Btn variant="secondary" busy={asking} disabled={busy(api)} onClick={() => void simpler()} data-testid="pl-simpler">
              {api.st.simpler.length ? t("pl.ex.simplerAgain") : t("pl.ex.simpler")}
            </Btn>
          ) : null}
          <Btn busy={api.st.phase === "sending"} disabled={asking} onClick={() => void api.answer({})} data-testid="pl-next">
            {t("mc.tip.got")}
          </Btn>
        </div>
      }
    >
      <div className="card pen tip-card">
        <span className="cap"><Icon name="spark" size={16} /> {t("mc.tip.cap")}</span>
        <p className="lp-rule" data-testid="pl-tip-text"><Lc v={step.text} /></p>
      </div>
      {step.examples.length ? (
        <section className="stack tight" aria-labelledby="pl-tip-ex">
          <h2 className="sec" id="pl-tip-ex">{t("pl.ex.examples")}</h2>
          <p className="sub small">{t("pl.ex.tapHint")}</p>
          <div className="card">
            {step.examples.map((e, i) => (
              <button
                type="button"
                key={i}
                className="ex-row"
                aria-expanded={open.has(i)}
                onClick={() => setOpen((s) => (s.has(i) ? new Set([...s].filter((x) => x !== i)) : new Set([...s, i])))}
                data-testid={`pl-ex-${i}`}
              >
                <span className="en">
                  <Tl text={e.en} target={zt} pinyin={e.pinyin} />
                </span>
                {open.has(i) ? <span className="gloss"><Lc v={e.gloss} /></span> : null}
              </button>
            ))}
          </div>
        </section>
      ) : null}
      {api.st.simpler.map((s, i) => (
        <div className="card pen simpler" key={i} data-testid="pl-simpler-card">
          <span className="cap">{t("pl.ex.simplerTitle")} · {t(`pl.ex.source.${s.source}` as MessageKey)}</span>
          {s.explanation ? <p className="sub ink"><Lc v={s.explanation} /></p> : null}
          <b>
            <Tl text={s.example_en} target={zt} pinyin={s.example_pinyin} />
          </b>
          <span className="sub"><Lc v={s.example_gloss} /></span>
        </div>
      ))}
    </StepFrame>
  );
}

/* ---------------------------------------------------------------- the pause between the parts */
export function PartDoneView({ api, step, kid, top, error, onLater }: StepProps<Extract<LessonStep, { type: "part_done" }>> & { onLater: () => void }) {
  const { t } = useI18n();
  useEffect(() => {
    haptic.notify("success");
  }, []);
  const total = Math.max(1, step.parts_total);
  return (
    <StepFrame
      top={top}
      error={error}
      testId="pl-part-done"
      foot={
        <div className="duo">
          <Btn variant="secondary" disabled={busy(api)} onClick={onLater} data-testid="pl-later">
            <Icon name="clock" size={18} />
            {t("mc.done.later")}
          </Btn>
          <Btn busy={api.st.phase === "sending"} onClick={() => void api.answer({})} data-testid="pl-next">
            {t("mc.done.go")}
          </Btn>
        </div>
      }
    >
      <div className="stack center lp-done">
        <Hero src={kid ? HERO.myatik : HERO.voltUp} alt="" />
        <h2 className="h1" data-testid="pl-part-title">{t(kid ? "mc.done.titleKid" : "mc.done.title", { n: step.part_index, m: total })}</h2>
        <div className="pd-parts" role="img" aria-label={t("mc.partsAria", { done: step.part_index, m: total, part: partName(t, step.part) })} data-testid="pl-part-strip">
          {PARTS.slice(0, total).map((p, i) => (
            <span key={p} className={cx("pd-part", i < step.part_index ? "done" : "pending")}>
              {i < step.part_index ? <Icon name="check" size={14} stroke={3} /> : null}
              {partName(t, p)}
            </span>
          ))}
        </div>
        {step.total > 0 ? <p className="sub ink" data-testid="pl-part-score">{t("mc.done.score", { c: step.correct, t: step.total })}</p> : null}
        <p className="sub">{step.next_part ? t("mc.done.next", { part: partName(t, step.next_part) }) : t("mc.done.last")}</p>
        <p className="sub small">{t("mc.done.laterNote")}</p>
      </div>
    </StepFrame>
  );
}

/* ---------------------------------------------------------------- «Послушай и выбери» */
/** Plays the word once when the item shows (no tap needed where the browser allows it), then by the big button.
 *  Sprint 11 (F11-1): Uzbek that cannot sound now (the server voice failed, the phrase is not prepared, no device
 *  voice) — the phrase as text with a note, never «Послушать ещё раз» without a button. */
export function ListenPrompt({ text, kid, voice = "en-GB", target = "en" }: { text: string; kid: boolean; voice?: Voice; target?: Target }) {
  const { t } = useI18n();
  const played = useRef(false);
  // sprint 11 (К7): Uzbek without the server voice — the device voice (no step «на слух» comes from lessons then)
  const { view, mode } = useListenView(voice, text);
  useEffect(() => {
    if (played.current || !text || mode === "checking" || mode === "none") return;
    played.current = true;
    let settled = false;
    // autoplay may be refused (iOS without a gesture): the button stays
    void playSpeech(text, voice, { speed: kid ? "slow" : "normal", deviceOnly: mode === "device" }).then(
      () => void (settled = true),
      (e: unknown) => {
        settled = true;
        quietSpeechFailure(voice, e, text);
      },
    );
    return () => {
      stopSpeech();
      // stopped before it sounded or failed (the remount of StrictMode): it may start once more (the request is shared)
      if (!settled) played.current = false;
    };
  }, [text, kid, voice, mode]);
  if (view === "text") return <ListenAsText text={text} target={target} testId="pl-listen-text" />;
  if (view === "wait") return <ListenWait testId="pl-listen" />;
  return (
    <div className="listen" data-testid="pl-listen">
      <SpeakButton big text={text} voice={voice} kid={kid} label={t("mc.listen.again")} testId="pl-listen-again" />
      <span className="sub small">{t("mc.listen.again")}</span>
    </div>
  );
}

/* ---------------------------------------------------------------- «Соедините пары» */
export function PairsBoard(props: {
  pairs: NonNullable<StepItem["pairs"]>;
  state: PairsState;
  onChange: (s: PairsState) => void;
  locked: boolean;
  /** after the check: the wrong pairs (from the right pairs of the feedback) */
  checked: { correct: boolean; correct_answer: string | null } | null;
  /** sprint 10: Chinese — characters with the pinyin of `left_pinyin` (by the switch; the easy mode — always) */
  target?: Target;
  easy?: boolean;
}) {
  const { t } = useI18n();
  const { pairs, state, locked, checked } = props;
  const zt = props.target ?? "en";
  const wrong = checked && !checked.correct ? pairsCorrection(checked.correct_answer, pairs.left) : new Map<number, string>();
  const num = (l: number) => state.pairs.findIndex((p) => p[0] === l) + 1;
  const tap = (side: "left" | "right", i: number) => {
    haptic.selection();
    props.onChange(pairsTap(state, side, i));
  };
  return (
    <div className="stack tight">
      <p className="sub small">{t("mc.pairs.note")}</p>
      <div className="pairs" data-testid="pl-pairs">
        <div className="pairs-col" role="group" aria-label={t(byTarget("mc.pairs.left", zt))} lang={textLangOf(zt)}>
          {pairs.left.map((w, i) => {
            const p = pairOfLeft(state, i);
            const bad = wrong.has(i);
            return (
              <button
                type="button"
                key={i}
                className={cx("pair-btn", state.pick === i && "pick", p && "paired", bad && "bad", checked && p && !bad && "good")}
                aria-pressed={state.pick === i || !!p}
                disabled={locked}
                onClick={() => tap("left", i)}
                data-testid={`pl-pair-l-${i}`}
              >
                {p ? <span className="pair-n" aria-label={t("mc.pairs.pair", { n: num(i) })}>{num(i)}</span> : null}
                {zt === "zh" ? <Tl text={w} target="zh" pinyin={pairs.left_pinyin?.[i] ?? null} easy={props.easy} /> : <span>{w}</span>}
                {bad ? <span className="pair-mark">✗ <span className="sr">{t("mc.pairs.wrong")}</span></span> : null}
              </button>
            );
          })}
        </div>
        <div className="pairs-col" role="group" aria-label={t("mc.pairs.right")}>
          {pairs.right.map((w, i) => {
            const p = pairOfRight(state, i);
            const bad = !!p && wrong.has(p[0]);
            return (
              <button
                type="button"
                key={i}
                className={cx("pair-btn", state.pickR === i && "pick", p && "paired", bad && "bad", checked && p && !bad && "good")}
                aria-pressed={state.pickR === i || !!p}
                disabled={locked}
                onClick={() => tap("right", i)}
                data-testid={`pl-pair-r-${i}`}
              >
                {p ? <span className="pair-n" aria-hidden="true">{num(p[0])}</span> : null}
                <span>{w}</span>
              </button>
            );
          })}
        </div>
      </div>
      {(state.pick !== null || state.pickR !== null) && !locked ? (
        <p className="sub small" role="status" data-testid="pl-pairs-picked">{t("mc.pairs.picked", { w: state.pick !== null ? (pairs.left[state.pick] ?? "") : (pairs.right[state.pickR ?? 0] ?? "") })}</p>
      ) : null}
      {wrong.size ? (
        <ul className="list" data-testid="pl-pairs-right">
          {[...wrong.entries()].map(([i, g]) => (
            <li className="row" key={i}>
              <span className="t">
                <b>
                  <WithText template={t("mc.pairs.rightIs", { en: SLOT, gloss: g })}>
                    <span lang={textLangOf(zt)}>{pairs.left[i] ?? ""}</span>
                  </WithText>
                </b>
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
