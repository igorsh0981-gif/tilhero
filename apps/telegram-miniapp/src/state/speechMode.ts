import type { MyLanguages } from "@tilhero/contracts/bff";
import { useEffect, useSyncExternalStore } from "react";
import { hasVoiceFor, isUzVariant, SpeechUnavailableError, serverSpeechDown, type SpeechVariant } from "../tg";
import { useOptionalApp } from "./app";

/**
 * Sprint 11 (К7, INTERNAL_API §6.1, §9; bff.ts «Спринт 11 · поток F»): how a phrase of Uzbek sounds.
 *
 *  - The voice of the pair (`MyLanguages.pairs[].voice` of the uz pair — the lever «Языки» of the admin) is `server` —
 *    the server speech (tts) with the device voice as its fallback, as English and Chinese.
 *  - `device` or `null` — the device voice only, if the device has an Uzbek one (few do); none — the button is hidden
 *    (not «an error on a tap»), listening of the placement test reports `listening-unavailable`.
 *  - The server answers 503 (VOICE_UNAVAILABLE — the voice is off, VOICE_NOT_PREPARED — the phrase is not prepared) and
 *    the device has no Uzbek voice: the learner gets no error — the buttons of Uzbek go away for this run of the app.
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

/** Is there a device voice of the language (undefined — not checked yet). */
const device = new Map<string, boolean>();
const pending = new Set<string>();
/** The server could not speak the language in this run (503 of tts and no device voice). */
const serverDown = new Set<string>();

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

/** The mode of a variant — pure (tests): `deviceVoice` undefined — not checked yet. */
export function speechModeOf(variant: SpeechVariant | undefined, pairVoice: "server" | "device" | null, deviceVoice: boolean | undefined, down = false): SpeechMode {
  if (!variant || !isUzVariant(variant)) return "server";
  if (pairVoice === "server" && !down) return "server";
  if (deviceVoice === undefined) return "checking";
  return deviceVoice ? "device" : "none";
}

/** The mode of the phrases of this variant (re-renders when the device check ends or the server goes down). */
export function useSpeechMode(variant: SpeechVariant | undefined): SpeechMode {
  const app = useOptionalApp();
  useSyncExternalStore(subscribe, snapshot, snapshot);
  const mode = speechModeOf(variant, uzPairVoice(app?.langs), device.get(LANG), serverDown.has(LANG));
  useEffect(() => {
    if (mode === "checking" && variant) checkDevice(variant);
  }, [mode, variant]);
  return mode;
}

/**
 * A failure of a played phrase of Uzbek (playSpeech rejected): the server is down (503 VOICE_UNAVAILABLE /
 * VOICE_NOT_PREPARED, no network) and the device had no voice — remember it (the buttons of Uzbek go away) and tell the
 * caller to stay silent. → true — handled (no toast); false — not Uzbek or another error (as before).
 */
export function quietSpeechFailure(variant: SpeechVariant | undefined, e: unknown): boolean {
  if (!variant || !isUzVariant(variant)) return false;
  if (!(e instanceof SpeechUnavailableError) && !serverSpeechDown(e)) return false;
  if (!serverDown.has(LANG)) {
    serverDown.add(LANG);
    emit();
  }
  return true;
}

/** Tests: forget the checks. */
export function resetSpeechModes(): void {
  device.clear();
  pending.clear();
  serverDown.clear();
  emit();
}
