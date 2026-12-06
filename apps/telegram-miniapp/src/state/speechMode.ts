import type { MyLanguages } from "@tilhero/contracts/bff";
import { useEffect, useSyncExternalStore } from "react";
import { AudioPlaybackError, fetchSpeech, hasVoiceFor, isUzVariant, SpeechUnavailableError, serverSpeechDown, speechText, type SpeechVariant } from "../tg";
import { useOptionalApp } from "./app";

/**
 * Sprint 11 (К7, INTERNAL_API §6.1, §9; bff.ts «Спринт 11 · поток F»): how a phrase of Uzbek sounds.
 *
 *  - The voice of the pair (`MyLanguages.pairs[].voice` of the uz pair — the lever «Языки» of the admin) is `server` —
 *    the server speech (tts) with the device voice as its fallback, as English and Chinese.
 *  - `device` or `null` — the device voice only, if the device has an Uzbek one (few do); none — the button is hidden
 *    (not «an error on a tap»), listening of the placement test reports `listening-unavailable`.
 *  - The server could not speak and the device has no Uzbek voice — the learner gets no error, and (review F11-1):
 *     · 503 VOICE_NOT_PREPARED — this phrase has no prepared sound (TTS_UZ_LIVE=false, a text edited without warming):
 *       only ITS button goes away, the other phrases keep sounding;
 *     · the voice as a whole (503 VOICE_UNAVAILABLE, SPEECH_UNAVAILABLE of the BFF, no network) — the buttons of Uzbek
 *       go away, but not «until the restart»: after a pause (1 min, doubling up to 10 min) the next screen with a phrase
 *       asks the server once more, quietly (a probe; meanwhile the mode is `checking`), and the buttons come back
 *       when it answers. The same back-off probes a phrase that was not prepared;
 *     · the file came but did not start (autoplay refused without a gesture, a broken file) — nothing is marked: the
 *       button stays, a tap tries again.
 *    A step «на слух» meanwhile shows the phrase as text (ListenAsText) — never «Послушать ещё раз» without a button.
 *
 * English and Chinese do not change: their mode is always `server` (the fallback of tg/tts.ts as before, R3).
 */
export type SpeechMode = "server" | "device" | "none" | "checking";

/** The language a mode is kept for (only Uzbek has modes). */
const LANG = "uz";
const listeners = new Set<() => void>();
let version = 0;
const emit = () => {
  version += 1;
  for (const f of listeners) f();
};
const subscribe = (f: () => void) => {
  listeners.add(f);
  return () => listeners.delete(f);
};
const snapshot = () => version;

/** The first pause before the server voice is asked again, and the longest one (the pause doubles after a failure). */
export const PROBE_FIRST_MS = 60_000;
export const PROBE_MAX_MS = 600_000;
/** The clock of the back-off (tests move it). */
let clock: () => number = () => Date.now();

/** A failure kept until `retryAt`; `wait` — its current pause. */
interface Down {
  retryAt: number;
  wait: number;
}
const later = (d: Down | null | undefined): Down => {
  const wait = d ? Math.min(d.wait * 2, PROBE_MAX_MS) : PROBE_FIRST_MS;
  return { retryAt: clock() + wait, wait };
};

/** Is there a device voice of the language (undefined — not checked yet). */
const device = new Map<string, boolean>();
const pending = new Set<string>();
/** The server voice of Uzbek failed as a whole and the device had none. */
let langDown: Down | null = null;
/** Phrases the server had no sound for (503 VOICE_NOT_PREPARED) and the device had no voice: `variant|text`. */
const missing = new Map<string, Down>();
/** Probes in flight, by phrase key. */
const probing = new Set<string>();

export const phraseKey = (variant: SpeechVariant, text: string): string => `${variant}|${speechText(text)}`;

function checkDevice(variant: SpeechVariant): void {
  if (device.has(LANG) || pending.has(LANG)) return;
  pending.add(LANG);
  void hasVoiceFor(variant)
    .then((ok) => device.set(LANG, ok), () => device.set(LANG, false))
    .finally(() => {
      pending.delete(LANG);
      emit();
    });
}

/** The voice of the uz pair: the field of «Мои языки»; no row or no field (the BFF before sprint 11) — server. */
export function uzPairVoice(langs: MyLanguages | null | undefined): "server" | "device" | null {
  const row = langs?.pairs.find((p) => p.target === LANG);
  return row && row.voice !== undefined ? row.voice : "server";
}

/** The mode of a variant — pure (tests): `deviceVoice` undefined — not checked yet; `down` — the server did not sound. */
export function speechModeOf(variant: SpeechVariant | undefined, pairVoice: "server" | "device" | null, deviceVoice: boolean | undefined, down = false): SpeechMode {
  if (!variant || !isUzVariant(variant)) return "server";
  if (pairVoice === "server" && !down) return "server";
  if (deviceVoice === undefined) return "checking";
  return deviceVoice ? "device" : "none";
}

/**
 * What a failure of the server speech means (pure; the error of playSpeech or of fetchSpeech):
 *  - `phrase` — 503 VOICE_NOT_PREPARED: this phrase has no prepared sound, the voice itself works;
 *  - `again` — the file came but did not start (AudioPlaybackError): nothing is missing;
 *  - `language` — the voice is off or out of reach (VOICE_UNAVAILABLE, SPEECH_UNAVAILABLE, network, anything else).
 */
export function speechFailureOf(e: unknown): "phrase" | "language" | "again" {
  const r = e instanceof SpeechUnavailableError && e.reason !== undefined ? e.reason : e;
  if (r instanceof AudioPlaybackError) return "again";
  const x = r as { status?: unknown; code?: unknown } | null;
  if (x && x.status === 503 && x.code === "VOICE_NOT_PREPARED") return "phrase";
  return "language";
}

/** The pauses of this phrase and of the whole voice are over (or a probe of it runs) — ask the server again. */
function probeDue(key: string): boolean {
  if (probing.has(key)) return true;
  const marks = [missing.get(key), langDown].filter((d): d is Down => !!d);
  return marks.length > 0 && marks.every((d) => clock() >= d.retryAt);
}

/** Ask the server once more for a phrase (quietly; the MP3 lands in the cache, so the next tap plays at once). */
function probe(variant: SpeechVariant, text: string): void {
  const key = phraseKey(variant, text);
  if (probing.has(key)) return;
  probing.add(key);
  fetchSpeech(text, variant, "normal", { quiet: true })
    .then(
      () => {
        langDown = null;
        missing.delete(key);
      },
      (e: unknown) => {
        if (speechFailureOf(e) === "phrase") {
          // the voice answers — only this phrase is still not prepared
          langDown = null;
          missing.set(key, later(missing.get(key)));
          return;
        }
        // the voice is still off: a longer pause for it (and for this phrase, if it was the one asked about)
        langDown = later(langDown);
        if (missing.has(key)) missing.set(key, later(missing.get(key)));
      },
    )
    .finally(() => {
      probing.delete(key);
      emit();
    });
}

/**
 * The mode of the phrases of this variant (re-renders when the device check or a probe ends or the server goes down).
 * `text` — the phrase of the caller: a phrase without prepared sound counts as down for it alone; a due probe makes the
 * mode `checking` until the server answers.
 */
export function useSpeechMode(variant: SpeechVariant | undefined, text?: string): SpeechMode {
  const app = useOptionalApp();
  useSyncExternalStore(subscribe, snapshot, snapshot);
  const pairVoice = uzPairVoice(app?.langs);
  const uz = !!variant && isUzVariant(variant);
  const key = uz && text ? phraseKey(variant, text) : null;
  const down = uz && (!!langDown || (key !== null && missing.has(key)));
  let mode = speechModeOf(variant, pairVoice, device.get(LANG), down);
  // the server may be back: rather than the fallback, wait for the probe (the step «на слух» does not flip twice)
  const due = mode === "none" && pairVoice === "server" && key !== null && probeDue(key);
  if (due) mode = "checking";
  useEffect(() => {
    if (!variant) return;
    if (due && text) probe(variant, text);
    else if (mode === "checking") checkDevice(variant);
  }, [mode, variant, text, due]);
  return mode;
}

/**
 * A failure of a played phrase of Uzbek (playSpeech rejected): the server did not sound and the device had no voice —
 * remember it (the phrase or the voice, see above) and tell the caller to stay silent. → true — handled (no toast);
 * false — not Uzbek, another error (429…) or the file just did not start (as before: the caller may say «недоступно»).
 * `text` — the phrase (without it a phrase failure counts for the whole voice).
 */
export function quietSpeechFailure(variant: SpeechVariant | undefined, e: unknown, text?: string): boolean {
  if (!variant || !isUzVariant(variant)) return false;
  if (!(e instanceof SpeechUnavailableError) && !serverSpeechDown(e)) return false;
  const kind = speechFailureOf(e);
  if (kind === "again") return false;
  if (kind === "phrase" && text) {
    const key = phraseKey(variant, text);
    if (!missing.has(key)) missing.set(key, later(null));
  } else if (!langDown) {
    langDown = later(null);
  }
  emit();
  return true;
}

/** Tests: forget the checks; `now` — the clock of the back-off. */
export function resetSpeechModes(now?: () => number): void {
  device.clear();
  pending.clear();
  langDown = null;
  missing.clear();
  probing.clear();
  clock = now ?? (() => Date.now());
  emit();
}
