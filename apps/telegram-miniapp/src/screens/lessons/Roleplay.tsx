import { useEffect, useRef, useState } from "react";
import { errorText } from "../../api/errors";
import { prefersReducedMotion } from "../../domain/game";
import { canTypeFreeText, chatBubbles, learnerLine, TEXT_MAX, type Bubble, type RoleplayStep } from "../../domain/lessons";
import { useI18n } from "../../i18n";
import { useDelayedFlag } from "../../state/hooks";
import { haptic, playSpeech, SpeechUnavailableError, type SpeechVariant } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, cx } from "../../ui/kit";
import { showToast } from "../../ui/overlays";
import { StepFrame, type StepProps } from "./steps";
import { byTarget } from "../../i18n";
import { langOfText, targetOf, textLangOf, type Target } from "../../domain/zh";
import { Tl } from "../../ui/zh";
import { Lc } from "../../ui/lc";
import { LatinHint, notLatin, UZ_FIELD, UzKeys } from "../../ui/uz";
import { quietSpeechFailure, useSpeechMode } from "../../state/speechMode";

export interface Character {
  name: string;
  role: { ru: string; uz: string } | null;
  voice: SpeechVariant;
}

/** Characters met in this scene (history turns carry only the id). */
export type Cast = Map<string, Character>;

/**
 * The roleplay as a chat (AT-43): bubbles of the character (name, role, «Прослушать» — server speech with the device
 * voice as a fallback, translation on tap), the learner's lines, the clarifying question after an unclear answer; the
 * replies as buttons (always), a text field only when free text is allowed (adults and teens, AI available, fewer than
 * two unclear answers on the node; never a child), «Подсказка» marked as counted. Sprint 9 (К5): «варианты сначала» — a
 * short lesson of A0–A1, a child, «Слишком сложно»: the replies first, the own answer behind «Ответить своими словами».
 */
export function RoleplayView({ api, step, kid, top, error, cast }: StepProps<RoleplayStep> & { cast: Cast }) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [asking, setAsking] = useState(false);
  /** sprint 9: «Ответить своими словами» opened the text field of a «choices first» node */
  const [own, setOwn] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const sending = api.st.phase === "sending";
  const pending = sending && api.st.pending?.stepId === step.step_id ? api.st.pending : null;
  // sprint 10: Chinese — the lines with pinyin (by the switch), the voice of the character (zh-CN / zh-CN-m)
  const zt = targetOf(step.lang);
  const bubbles: Bubble[] = chatBubbles(step, api.st.chat, api.st.reply);
  if (pending) {
    const choice = "choice_id" in pending.body ? step.choices.find((c) => c.choice_id === (pending.body as { choice_id?: string }).choice_id) : undefined;
    bubbles.push({ id: "pending", who: "learner", text: learnerLine(step, pending.body), gloss: null, characterId: null, pending: true, pinyin: choice?.text_pinyin ?? null });
  }
  const canType = canTypeFreeText(step, kid);
  const typing = canType && (!step.choices_first || own);
  const choicesOnly = !kid && step.free_text_allowed && step.unclear_attempts >= 2;
  const value = text.trim();
  const field = useRef<HTMLTextAreaElement>(null);
  // sprint 11 (К8): the free answer of Uzbek — Latin only: Cyrillic → «Пишите латиницей», the send button is off
  const latinOff = zt === "uz" && notLatin(text);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end", behavior: prefersReducedMotion() ? "auto" : "smooth" });
  }, [bubbles.length, step.step_id]);
  // a successful send clears the field; a lost one keeps it (the same text is re-sent)
  const prevPhase = useRef(api.st.phase);
  useEffect(() => {
    if (prevPhase.current === "sending" && api.st.phase === "ready" && !api.st.error) setText("");
    prevPhase.current = api.st.phase;
  }, [api.st.phase, api.st.error]);

  const send = (body: { choice_id: string } | { text: string }) => {
    haptic.selection();
    void api.answer(body);
  };
  const hint = async () => {
    setAsking(true);
    try {
      await api.hint();
    } finally {
      setAsking(false);
    }
  };

  const foot = typing ? (
    <div className="stack tight">
      <label className="lb" htmlFor="rp-in">
        {t("pl.rp.orType")}
      </label>
      <div className="rp-input">
        <textarea
          ref={field}
          id="rp-in"
          className="inp"
          lang={textLangOf(zt)}
          {...(zt === "uz" ? UZ_FIELD : {})}
          rows={1}
          maxLength={TEXT_MAX}
          placeholder={t(zt === "zh" ? "zh.rp.placeholder" : zt === "uz" ? "uz.rp.placeholder" : "pl.rp.placeholder")}
          aria-label={t(byTarget("pl.rp.inputLabel", zt))}
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={sending}
          aria-invalid={latinOff || undefined}
          aria-describedby={latinOff ? "rp-latin" : undefined}
          data-testid="rp-input"
        />
        <button type="button" className="rp-send" aria-label={t("pl.rp.send")} disabled={!value || sending || latinOff} onClick={() => !latinOff && send({ text: value })} data-testid="rp-send">
          {sending ? <span className="spin" aria-hidden="true" /> : <Icon name="send" size={20} />}
        </button>
      </div>
      {zt === "uz" ? <UzKeys field={field} value={text} onChange={setText} disabled={sending} maxLength={TEXT_MAX} testId="rp-uz-keys" /> : null}
      {latinOff ? <LatinHint id="rp-latin" testId="rp-latin" /> : null}
      {text.length > TEXT_MAX - 100 ? <p className="rp-count" aria-live="polite">{t("pl.rp.count", { n: text.length, m: TEXT_MAX })}</p> : null}
    </div>
  ) : null;

  return (
    <StepFrame top={top} error={error} foot={foot} testId="pl-roleplay">
      <ChatList bubbles={bubbles} cast={cast} target={zt} />
      {choicesOnly ? (
        <p className="sub" role="status" data-testid="rp-choices-only">{t("pl.rp.choicesOnly")}</p>
      ) : null}
      <section className="stack tight" aria-labelledby="rp-choose">
        <h2 className="sec" id="rp-choose">{kid ? t("pl.rp.chooseKid") : t("pl.rp.choose")}</h2>
        <div className="choices" data-testid="rp-choices">
          {step.choices.map((c) => (
            <button type="button" key={c.choice_id} className="choice" disabled={sending} onClick={() => send({ choice_id: c.choice_id })} data-testid={`rp-choice-${c.choice_id}`}>
              <Icon name="chat" size={18} />
              <Tl text={c.text_en} target={zt} pinyin={c.text_pinyin} />
            </button>
          ))}
        </div>
      </section>
      {canType && step.choices_first ? (
        own ? (
          <Btn variant="link" disabled={sending} onClick={() => setOwn(false)} data-testid="rp-choices-back">
            {t("mc.rp.backToChoices")}
          </Btn>
        ) : (
          <Btn variant="secondary" disabled={sending} onClick={() => setOwn(true)} data-testid="rp-own-words">
            <Icon name="chat" size={18} />
            {t("mc.rp.ownWords")}
          </Btn>
        )
      ) : null}
      {step.hint_available ? (
        api.st.hint ? (
          <div className="card warn stack tight" data-testid="rp-hint">
            <p className="sub ink"><Lc v={api.st.hint} /></p>
            <p className="sub small">{t("pl.rp.hintNote")}</p>
          </div>
        ) : (
          <Btn variant="link" busy={asking} disabled={sending} onClick={() => void hint()} data-testid="rp-hint-btn">
            <Icon name="spark" size={18} />
            {t("pl.rp.hint")} · <span className="sub small">{t("pl.rp.hintCounted")}</span>
          </Btn>
        )
      ) : null}
      <div ref={end} />
    </StepFrame>
  );
}

/** The chat bubbles (also shown above the outcome of the scene). */
export function ChatList({ bubbles, cast, target = "en" }: { bubbles: readonly Bubble[]; cast: Cast; target?: Target }) {
  return (
    <div className="chat" data-testid="rp-chat" aria-live="polite">
      {bubbles.map((b) =>
        b.who === "learner" ? <LearnerBubble key={b.id} b={b} target={target} /> : <CharacterBubble key={b.id} b={b} who={b.characterId ? cast.get(b.characterId) : undefined} target={target} />,
      )}
    </div>
  );
}

function LearnerBubble({ b, target }: { b: Bubble; target: Target }) {
  const { t } = useI18n();
  return (
    <div className={cx("bub me", b.pending && "pending")} data-testid="rp-me">
      <span className="sr">{t("pl.rp.you")}: </span>
      <Tl text={b.text} target={target} pinyin={b.pinyin} />
    </div>
  );
}

function CharacterBubble({ b, who, target }: { b: Bubble; who: Character | undefined; target: Target }) {
  const { t, fmt } = useI18n();
  const [gloss, setGloss] = useState(false);
  const [phase, setPhase] = useState<"idle" | "waiting" | "playing">("idle");
  const loading = useDelayedFlag(phase === "waiting");
  const alive = useRef(true);
  const voice: SpeechVariant = who?.voice ?? (target === "zh" ? "zh-CN" : target === "uz" ? "uz-UZ" : "en-GB");
  // sprint 11 (К7): Uzbek without the server voice — the device voice or no «Прослушать»
  const mode = useSpeechMode(voice, b.text);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  /** Server speech in the character's voice; synchronous in the tap handler (iOS plays only from a gesture). */
  const listen = () => {
    if (phase !== "idle") return;
    setPhase("waiting");
    playSpeech(b.text, voice, {
      deviceOnly: mode === "device",
      onStart: () => {
        if (alive.current) setPhase("playing");
      },
    })
      .catch((e: unknown) => {
        if (quietSpeechFailure(voice, e, b.text)) return;
        showToast(e instanceof SpeechUnavailableError ? t("pl.rp.noVoice") : errorText(e, t, fmt.mmss));
      })
      .finally(() => {
        if (alive.current) setPhase("idle");
      });
  };
  return (
    <div className={cx("bub ch", b.clarification && "clar")} data-testid={b.clarification ? "rp-clarify" : "rp-ch"}>
      {who ? (
        <span className="who">
          <span lang={langOfText(who.name, target)} className="nm">{who.name}</span>
          {b.clarification ? <span> · {t("pl.rp.clarifies")}</span> : who.role ? <span> · <Lc v={who.role} /></span> : null}
        </span>
      ) : null}
      <span className="en">
        <Tl text={b.text} target={target} pinyin={b.pinyin} />
      </span>
      {gloss && b.gloss ? <span className="gl" data-testid="rp-gloss"><Lc v={b.gloss} /></span> : null}
      <span className="bub-acts">
        {mode === "server" || mode === "device" ? (
          <button type="button" className="lnk" onClick={listen} disabled={phase !== "idle"} aria-busy={phase === "waiting"} data-testid="rp-listen">
            <Icon name="volume" size={16} />
            {loading ? t("sp.loading") : t("pl.rp.listen")}
          </button>
        ) : null}
        {b.gloss ? (
          <button type="button" className="lnk" aria-expanded={gloss} onClick={() => setGloss(!gloss)} data-testid="rp-translate">
            {gloss ? t("pl.rp.hideTranslate") : t("pl.rp.translate")}
          </button>
        ) : null}
      </span>
    </div>
  );
}
