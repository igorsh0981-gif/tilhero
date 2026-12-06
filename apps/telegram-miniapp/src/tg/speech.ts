/**
 * Speech synthesis of the device (Web Speech API, speechSynthesis). Since release 4.1 it is only the fallback of the
 * server speech (tts.ts: MP3 from POST /v1/speech): inside Telegram on Android there is no synthesis at all, on iOS it
 * goes to a channel the volume buttons do not control. Used only when the server speech is unavailable (503 / no
 * network / the file does not start). No en-* voice → the caller says «недоступно».
 * Voices load asynchronously in Chrome / Android WebView: wait for `voiceschanged` (bounded).
 */
export type EnVariant = "en-GB" | "en-US";
/** Sprint 10: the voice of the server speech — English or Chinese (zh-CN female, zh-CN-m male; К12); sprint 11 — Uzbek
 *  (uz-UZ, uz-UZ-m: the second voice of dialogues; a model with one speaker sounds the same). */
export type SpeechVariant = EnVariant | "zh-CN" | "zh-CN-m" | "uz-UZ" | "uz-UZ-m";
export const isZhVariant = (v: string | undefined): v is "zh-CN" | "zh-CN-m" => v === "zh-CN" || v === "zh-CN-m";
/** Sprint 11: a voice of Uzbek (the text is Latin). */
export const isUzVariant = (v: string | undefined): v is "uz-UZ" | "uz-UZ-m" => v === "uz-UZ" || v === "uz-UZ-m";
/** BCP 47 language of a variant for the device synthesis (zh-CN-m / uz-UZ-m are the male voices of the server only). */
export const deviceLangOf = (v: SpeechVariant): string => (isZhVariant(v) ? "zh-CN" : isUzVariant(v) ? "uz-UZ" : v);

interface VoiceLike {
  lang: string;
  name: string;
  localService?: boolean;
  default?: boolean;
}

function synth(): SpeechSynthesis | null {
  try {
    return typeof window !== "undefined" && "speechSynthesis" in window && window.speechSynthesis ? window.speechSynthesis : null;
  } catch {
    return null;
  }
}

const norm = (lang: string) => lang.replace("_", "-").toLowerCase();

/** The English voice to use: the preferred variant, then en-GB, en-US, then any en-*; local voices first. */
export function pickEnglishVoice<V extends VoiceLike>(voices: readonly V[], prefer?: EnVariant): V | null {
  const en = voices.filter((v) => norm(v.lang).startsWith("en"));
  if (!en.length) return null;
  const order = [prefer, "en-GB", "en-US"].filter(Boolean).map((x) => x!.toLowerCase());
  const score = (v: V) => {
    const i = order.indexOf(norm(v.lang));
    return (i < 0 ? order.length : i) * 2 + (v.localService === false ? 1 : 0);
  };
  return [...en].sort((a, b) => score(a) - score(b))[0] ?? null;
}

/** Device voices, waiting up to `timeoutMs` for the first `voiceschanged`. */
export function loadVoices(timeoutMs = 1500): Promise<SpeechSynthesisVoice[]> {
  const s = synth();
  if (!s) return Promise.resolve([]);
  const now = s.getVoices();
  if (now.length) return Promise.resolve(now);
  return new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      s.removeEventListener?.("voiceschanged", finish);
      resolve(s.getVoices());
    };
    s.addEventListener?.("voiceschanged", finish);
    setTimeout(finish, timeoutMs);
  });
}

/** Sprint 10: a Chinese device voice — zh-CN first, then any zh-* (cmn-*); local voices first. */
export function pickChineseVoice<V extends VoiceLike>(voices: readonly V[]): V | null {
  const zh = voices.filter((v) => /^(zh|cmn)([-_]|$)/.test(norm(v.lang)));
  if (!zh.length) return null;
  const score = (v: V) => (norm(v.lang) === "zh-cn" ? 0 : norm(v.lang).startsWith("zh-hans") ? 1 : 2) * 2 + (v.localService === false ? 1 : 0);
  return [...zh].sort((a, b) => score(a) - score(b))[0] ?? null;
}

/** Sprint 11: an Uzbek device voice — uz-Latn-UZ / uz-UZ first, then any uz-* except the Cyrillic one (uz-Cyrl: the
 *  course is Latin); local voices first. Few devices have one (К7: no voice — the button is hidden). */
export function pickUzbekVoice<V extends VoiceLike>(voices: readonly V[]): V | null {
  const uz = voices.filter((v) => /^uz([-_]|$)/.test(norm(v.lang)) && !norm(v.lang).includes("cyrl"));
  if (!uz.length) return null;
  const score = (v: V) => (norm(v.lang) === "uz-latn-uz" || norm(v.lang) === "uz-uz" ? 0 : 1) * 2 + (v.localService === false ? 1 : 0);
  return [...uz].sort((a, b) => score(a) - score(b))[0] ?? null;
}

/** The device voice for a variant — by the language of the variant: Chinese for zh-*, Uzbek for uz-*, English otherwise
 *  (an English voice never reads Chinese or Uzbek). */
export function pickVoice<V extends VoiceLike>(voices: readonly V[], variant: SpeechVariant): V | null {
  if (isZhVariant(variant)) return pickChineseVoice(voices);
  if (isUzVariant(variant)) return pickUzbekVoice(voices);
  return pickEnglishVoice(voices, variant);
}

/** Sprint 11: is there a device voice for this variant (Uzbek — К7: the button only with it)? */
export async function hasVoiceFor(variant: SpeechVariant, timeoutMs?: number): Promise<boolean> {
  return pickVoice(await loadVoices(timeoutMs), variant) !== null;
}

/** Is there an English voice on this device? */
export async function hasEnglishVoice(timeoutMs?: number): Promise<boolean> {
  return pickEnglishVoice(await loadVoices(timeoutMs)) !== null;
}

/** No `start` from the engine within this time — the phrase is given up (some WebViews accept speak() and stay silent). */
export const SPEAK_START_TIMEOUT_MS = 5000;

export interface SpeakOptions {
  voice?: SpeechSynthesisVoice | null;
  variant?: SpeechVariant;
  rate?: number;
  /** the phrase actually started sounding (`start`, or a normal `end` without one) */
  onStart?: () => void;
  startTimeoutMs?: number;
}

/**
 * Speak one phrase; resolves when it ends, fails or is cancelled — with `true` if it actually sounded. A previous
 * phrase is cancelled.
 */
export function speak(text: string, opts: SpeakOptions = {}): Promise<boolean> {
  const s = synth();
  if (!s || typeof SpeechSynthesisUtterance === "undefined") return Promise.reject(new Error("no speech synthesis"));
  return new Promise((resolve) => {
    s.cancel();
    const u = new SpeechSynthesisUtterance(text);
    const v = opts.voice ?? null;
    if (v) u.voice = v;
    u.lang = v?.lang ?? (opts.variant ? deviceLangOf(opts.variant) : "en-GB");
    u.rate = opts.rate ?? 0.95;
    let started = false;
    let done = false;
    const start = () => {
      if (started || done) return;
      started = true;
      clearTimeout(timer);
      opts.onStart?.();
    };
    const finish = (ok: boolean) => {
      if (done) return;
      if (ok) start();
      done = true;
      clearTimeout(timer);
      resolve(started);
    };
    const timer = setTimeout(() => {
      if (started || done) return;
      finish(false);
      s.cancel();
    }, opts.startTimeoutMs ?? SPEAK_START_TIMEOUT_MS);
    u.onstart = () => start();
    u.onend = () => finish(true);
    u.onerror = () => finish(false);
    s.speak(u);
  });
}

export function stopSpeaking(): void {
  synth()?.cancel();
}
