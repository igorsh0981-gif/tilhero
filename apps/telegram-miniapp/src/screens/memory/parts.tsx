import type { CardKind, CardStatus, CardStrength } from "@tilhero/contracts/bff";
import type { GlossarySource } from "@tilhero/contracts/content";
import { useEffect, useRef, useState } from "react";
import { errorText } from "../../api/errors";
import { isLetterTiles, STRENGTH_BARS, tilesFree, tilesPick, tilesStart, tilesText, tilesUndo, tilesUnpick, type Tiles } from "../../domain/memory";
import { useI18n, type MessageKey } from "../../i18n";
import { useDelayedFlag } from "../../state/hooks";
import { haptic, playSpeech, prefetchSpeech, SpeechUnavailableError, stopSpeech, type SpeechSpeed, type SpeechVariant } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, cx, Pill } from "../../ui/kit";
import { joinWords, textLangOf, type Target } from "../../domain/zh";
import { Tl } from "../../ui/zh";
import { showToast } from "../../ui/overlays";
import { quietSpeechFailure, useSpeechMode, type SpeechMode } from "../../state/speechMode";

/** Strength of a card: bars AND a word (never colour alone); the full phrase for screen readers. */
export function Strength({ value, compact }: { value: CardStrength; compact?: boolean }) {
  const { t } = useI18n();
  const n = STRENGTH_BARS[value];
  const word = t(`mem.strength.${value}` as MessageKey);
  return (
    <span className={cx("strength", `s-${value}`, compact && "compact")} role="img" aria-label={t("mem.strength.aria", { s: word })} data-testid="strength" data-strength={value}>
      <span className="bars" aria-hidden="true">
        {[1, 2, 3].map((i) => (
          <i key={i} className={cx(i <= n && "on")} />
        ))}
      </span>
      <span className="w" aria-hidden="true">{word}</span>
    </span>
  );
}

export function KindPill({ kind }: { kind: CardKind }) {
  const { t } = useI18n();
  return <Pill tone="mute">{t(`mem.kind.${kind}` as MessageKey)}</Pill>;
}

const STATUS_TONE: Record<CardStatus, "ok" | "warn" | "mute" | undefined> = { new: "mute", learning: undefined, review: undefined, known: "ok", frozen: "warn" };
export function StatusPill({ status }: { status: CardStatus }) {
  const { t } = useI18n();
  return (
    <Pill tone={STATUS_TONE[status]}>
      {status === "known" ? <Icon name="check" size={14} stroke={3} /> : null}
      {t(`mem.status.${status}` as MessageKey)}
    </Pill>
  );
}

/** Where the translation comes from: the course dictionary, a methodologist, the AI (marked, checked later). */
export function GlossSourceNote({ source, unreviewed }: { source: GlossarySource | null; unreviewed?: boolean }) {
  const { t } = useI18n();
  if (!source) return null;
  return (
    <p className={cx("sub small gl-src", source === "ai" && "ai")} data-testid="gloss-source" data-source={source}>
      {source === "ai" ? <Icon name="spark" size={14} /> : <Icon name="book" size={14} />}
      {source === "ai" ? (unreviewed === false ? t("mem.src.aiChecked") : t("mem.src.ai")) : t(`mem.src.${source}` as MessageKey)}
    </p>
  );
}

/**
 * «Озвучить»: server speech (tg/tts.ts — MP3 of the BFF, iOS unlock in the tap, the device voice as a fallback). The
 * phrase is fetched when the button shows, so the first tap plays at once. Children hear it slower.
 */
/** `ariaLabel` — the name for the screen reader when there are many buttons on a screen («Послушать: go»); it keeps the
 *  visible label in it. */
export function SpeakButton(props: { text: string; voice?: SpeechVariant; label?: string; ariaLabel?: string; kid?: boolean; testId?: string; big?: boolean; className?: string }) {
  const { t, fmt } = useI18n();
  const [phase, setPhase] = useState<"idle" | "waiting" | "playing">("idle");
  const loading = useDelayedFlag(phase === "waiting");
  const alive = useRef(true);
  const voice = props.voice ?? "en-GB";
  const speed: SpeechSpeed = props.kid ? "slow" : "normal";
  // sprint 11 (К7): Uzbek without the server voice — the device voice, or no button at all (F11-1: per phrase)
  const mode = useSpeechMode(voice, props.text);
  useEffect(() => {
    alive.current = true;
    if (props.text && mode === "server") void prefetchSpeech(props.text, voice, speed);
    return () => {
      alive.current = false;
    };
  }, [props.text, voice, speed, mode]);
  useEffect(() => () => stopSpeech(), []);
  /** Synchronous in the tap handler (iOS). */
  const play = () => {
    if (phase !== "idle" || !props.text) return;
    haptic.impact("light");
    setPhase("waiting");
    playSpeech(props.text, voice, {
      speed,
      deviceOnly: mode === "device",
      onStart: () => {
        if (alive.current) setPhase("playing");
      },
    })
      .catch((e: unknown) => {
        // sprint 11: Uzbek — 503 of tts and no device voice: no error, the button goes away (F11-1: VOICE_NOT_PREPARED —
        // only this phrase)
        if (quietSpeechFailure(voice, e, props.text)) return;
        showToast(e instanceof SpeechUnavailableError ? t("mem.noVoice") : errorText(e, t, fmt.mmss));
      })
      .finally(() => {
        if (alive.current) setPhase("idle");
      });
  };
  if (mode === "none" || mode === "checking") return null;
  const label = props.label ?? t("mem.listen");
  if (props.big) {
    return (
      <button
        type="button"
        className={cx("listen-btn", phase === "playing" && "playing", props.className)}
        onClick={play}
        disabled={phase !== "idle"}
        aria-busy={phase === "waiting"}
        aria-label={props.ariaLabel ?? label}
        data-testid={props.testId ?? "speak"}
      >
        <Icon name={phase === "playing" ? "volume" : "play"} size={34} />
      </button>
    );
  }
  return (
    <button type="button" className={cx("lnk speak", props.className)} onClick={play} disabled={phase !== "idle"} aria-busy={phase === "waiting"} aria-label={props.ariaLabel} data-testid={props.testId ?? "speak"}>
      <Icon name="volume" size={18} />
      {loading ? t("sp.loading") : label}
    </button>
  );
}

/**
 * Sprint 11 (review F11-1): how a step «на слух» shows its phrase — `sound` (the big button), `wait` (the mode is being
 * found out: the device voice or a probe of the server), `text` (Uzbek cannot sound now: the server voice failed or this
 * phrase is not prepared, and the device has no Uzbek voice). `text` sticks for the phrase: a probe that brings the
 * voice back later does not swap the text under the learner. English and Chinese are always `sound`.
 */
export function useListenView(voice: SpeechVariant, text: string): { view: "sound" | "wait" | "text"; mode: SpeechMode } {
  const mode = useSpeechMode(voice, text);
  const [silentFor, setSilentFor] = useState<string | null>(null);
  useEffect(() => {
    if (mode === "none") setSilentFor(text);
  }, [mode, text]);
  const view = mode === "none" || silentFor === text ? "text" : mode === "checking" ? "wait" : "sound";
  return { view, mode };
}

/**
 * Sprint 11 (review F11-1): the phrase of a step «на слух» as text, with a plain note — the step becomes reading instead
 * of «Послушать ещё раз» without a button and a guess (lessons fix «на слух» in the plan at the start, so a failure of
 * tts in the middle of a lesson or «Повторения» leaves such steps). The answer is checked by the server as usual.
 */
export function ListenAsText({ text, target, testId }: { text: string; target: Target; testId: string }) {
  const { t } = useI18n();
  return (
    <div className="card pen notice listen-text" role="note" data-testid={testId}>
      <Icon name="info" size={20} />
      <div className="stack tight">
        <p className="sub ink">{t("mc.listen.noVoice")}</p>
        <b className="listen-phrase" lang={textLangOf(target)} data-testid={`${testId}-phrase`}>
          {text}
        </b>
      </div>
    </div>
  );
}

/** The place of the big button while the mode is found out (no label without a button, no jump when it comes). */
export function ListenWait({ testId }: { testId: string }) {
  return (
    <div className="listen" aria-busy="true" data-testid={testId}>
      <span className="listen-btn listen-ph" aria-hidden="true" />
    </div>
  );
}

/** «Собери»: tap a tile to add it, tap it in the answer to give it back, «Отменить» — the last one, «Сначала» — all.
 *  Shared by «Повторение дня» and (sprint 9) the assembly of a phrase in a short lesson. */
export function TileBoard({ tiles, state, onChange, locked, label, idPrefix = "rv", target = "en", pinyin = null }: {
  tiles: string[];
  state: Tiles;
  onChange: (s: Tiles) => void;
  locked: boolean;
  label?: string;
  idPrefix?: string;
  /** sprint 10: Chinese — words glued without spaces (К2), characters with their pinyin (when shown) */
  target?: Target;
  /** the pinyin of the tiles to show (null — hidden by the switch or none) */
  pinyin?: readonly string[] | null;
}) {
  const { t } = useI18n();
  const letters = isLetterTiles(tiles);
  const free = tilesFree(state, tiles.length);
  const zh = target === "zh";
  const tile = (i: number) => (zh ? <Tl text={tiles[i] ?? ""} target="zh" pinyin={pinyin?.[i] ?? null} easy center /> : tiles[i]);
  return (
    <div className="stack tight">
      <p className="lb" id={`${idPrefix}-line-l`}>{label ?? t("rv.assemble.line")}</p>
      <div className={cx("ow-line rv-line", letters && "letters", zh && "zh")} role="group" aria-labelledby={`${idPrefix}-line-l`} lang={textLangOf(target)} data-testid={`${idPrefix}-line`} aria-live="polite">
        {state.picked.length === 0 ? <span className="ph" lang="ru">{t("dx.order.empty")}</span> : null}
        {state.picked.map((i, k) => (
          <button
            key={i}
            type="button"
            className="ow-word"
            disabled={locked}
            onClick={() => onChange(tilesUnpick(state, i))}
            aria-label={t("dx.order.remove", { w: tiles[i] ?? "" })}
            data-testid={`${idPrefix}-line-${k}`}
          >
            {tile(i)}
          </button>
        ))}
      </div>
      {zh && state.picked.length ? (
        // sprint 10: the phrase as it is written — without spaces
        <p className="zh-joined" lang="zh-Hans" data-testid={`${idPrefix}-joined`}>{joinWords("zh", state.picked.map((i) => tiles[i] ?? ""))}</p>
      ) : null}
      <p className="sr" aria-live="polite" data-testid={`${idPrefix}-assembled`} lang={zh ? "zh-Hans" : undefined}>
        {zh ? joinWords("zh", state.picked.map((i) => tiles[i] ?? "")) : tilesText(state, tiles)}
      </p>
      <div className="hrow between">
        <p className="lb" id={`${idPrefix}-bank-l`}>{t("dx.order.bank")}</p>
        <span className="hrow">
          <Btn variant="link" disabled={locked || !state.picked.length} onClick={() => onChange(tilesUndo(state))} data-testid={`${idPrefix}-undo`}>
            {t("rv.assemble.undo")}
          </Btn>
          <Btn variant="link" disabled={locked || !state.picked.length} onClick={() => onChange(tilesStart())} data-testid={`${idPrefix}-clear`}>
            {t("dx.order.reset")}
          </Btn>
        </span>
      </div>
      <div className={cx("ow-bank", letters && "letters", zh && "zh")} role="group" aria-labelledby={`${idPrefix}-bank-l`} lang={textLangOf(target)} data-testid={`${idPrefix}-bank`}>
        {free.map((i) => (
          <button
            key={i}
            type="button"
            className="ow-word"
            disabled={locked}
            onClick={() => onChange(tilesPick(state, i, tiles.length))}
            aria-label={t("dx.order.add", { w: tiles[i] ?? "" })}
            data-testid={`${idPrefix}-tile-${i}`}
          >
            {tile(i)}
          </button>
        ))}
      </div>
    </div>
  );
}
