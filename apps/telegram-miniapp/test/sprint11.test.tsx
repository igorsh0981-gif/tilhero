/**
 * Sprint 11 in the Mini App (bff.ts «Спринт 11 · поток F», INTERNAL_API §9): Uzbek — the common Target (en | zh | uz),
 * the texts `*.uz` (byTarget), the keys oʻ gʻ ʼ (UzKeys inserts the canon of @tilhero/contracts/uz at the caret), the
 * Latin hint (Cyrillic → «Пишите латиницей», 422 ANSWER_INVALID {reason: script}), the voice of the pair (К7: no server
 * voice — the device voice or no button; 503 of tts — silently), the content of ru-uz in Russian with the Uzbek interface
 * (К5: no empty string, `lang="ru"`), the language of a placement test item by the pair. English and Chinese do not change
 * (the sprint 9 / 10 suites).
 */
import type { DiagnosticItem, LearningPlan, LessonSession, MyLanguages as MyLanguagesData, SessionResponse } from "@tilhero/contracts/bff";
import { OKINA, TUTUK } from "@tilhero/contracts/uz";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { MockContent } from "../e2e/fixtures/content";
import { MockLessons, UZ_LESSON } from "../e2e/fixtures/lessons";
import { MockMemory, compareTypedUz } from "../e2e/fixtures/memory";
import { createBff } from "../src/api/bff";
import { ApiClient } from "../src/api/client";
import { ApiError, errorText } from "../src/api/errors";
import { FALLBACK_CONFIG } from "../src/config/experience";
import { playerMarker } from "../src/domain/lessons";
import { availablePairs, defaultFeatures, glyphLangOf, joinWords, langOfText, targetOf, targetOfPair, targetOfText, textLangOf, voiceOf } from "../src/domain/zh";
import { byTarget, DICTS, I18nProvider, translate } from "../src/i18n";
import { ruUz } from "../src/i18n/ru.uz";
import { uzUz } from "../src/i18n/uz.uz";
import { ItemView as DiagItemView } from "../src/screens/diagnostics/ItemView";
import { optionsLang } from "../src/screens/lessons/steps";
import { LessonPlayer } from "../src/screens/lessons/Player";
import { reviewOptionsLang } from "../src/screens/memory/ReviewPlayer";
import { SpeakButton } from "../src/screens/memory/parts";
import { AppProvider, type AppCtx } from "../src/state/app";
import { useNav } from "../src/state/nav";
import { PROBE_FIRST_MS, quietSpeechFailure, resetSpeechModes, speechFailureOf, speechModeOf, uzPairVoice } from "../src/state/speechMode";
import { courseBands } from "../src/state/study";
import { deviceLangOf, isUzVariant, pickUzbekVoice, pickVoice } from "../src/tg/speech";
import { AudioPlaybackError, createSpeechPlayer, setSpeechSource, SpeechUnavailableError, type AudioLike } from "../src/tg/tts";
import { ListenPrompt } from "../src/screens/lessons/microSteps";
import { fallbackLang, Lc } from "../src/ui/lc";
import { PopupHost, ToastHost } from "../src/ui/overlays";
import { insertAt, notLatin, UZ_KEYS, UzKeys } from "../src/ui/uz";

const ME = "6f1c2b3a-1111-4a2b-9c3d-000000000011";
const RU = (ru: string) => ({ ru, uz: "" });
const CYR_RE = /[Ѐ-ӿ]/;

beforeEach(() => {
  resetSpeechModes();
  playerMarker.clear();
  window.sessionStorage.clear();
  window.localStorage.clear();
});
afterEach(() => {
  playerMarker.clear();
  vi.unstubAllGlobals();
});

/* ================================================================ pure logic */

describe("the common Target (domain/zh): en | zh | uz", () => {
  it("the target of a pair and of a field; unknown — English (R3)", () => {
    expect(targetOfPair("ru-uz")).toBe("uz");
    expect(targetOfPair("en-uz")).toBe("uz");
    expect(targetOfPair("ru-zh")).toBe("zh");
    expect(targetOfPair("ru-kk")).toBe("en");
    expect(targetOf("uz")).toBe("uz");
    expect(targetOf("kk")).toBe("en");
    expect(textLangOf("uz")).toBe("uz-Latn");
    expect(voiceOf("uz")).toBe("uz-UZ");
    expect(glyphLangOf("uz")).toBe("uz-Latn");
    expect(glyphLangOf("en")).toBeUndefined();
    expect(joinWords("uz", ["Mening", "ismim", "Aziz."])).toBe("Mening ismim Aziz.");
    expect(defaultFeatures("uz")).toEqual({ duels: false, pair_lessons: false, media: false, reading: false, pronunciation: false });
  });
  it("a text without `lang`: characters — Chinese; Latin — the language of the context (Uzbek), English by default", () => {
    expect(langOfText("oʻgʻil", "uz")).toBe("uz-Latn");
    expect(langOfText("oʻgʻil")).toBe("en");
    expect(targetOfText("你好", "uz")).toBe("zh");
    expect(langOfText("Thank you", "zh")).toBe("en");
  });
  it("the bands of uz-core without labels — A0–B1 (no B2); English — every band, as before", () => {
    expect(courseBands(null, "uz")).toEqual(["A0", "A1", "A2", "B1"]);
    expect(courseBands(null)).toEqual(["A0", "A1", "A2", "B1", "B2"]);
    expect(courseBands(null, "en")).toEqual(["A0", "A1", "A2", "B1", "B2"]);
  });
  it("the pairs the learner can study: three for an adult, English only for a child (BFF: audiences)", () => {
    const c = new MockContent();
    expect(availablePairs(c.languages({ zh: true, uz: {} })).map((p) => p.pair_id)).toEqual(["ru-en", "ru-zh", "ru-uz"]);
    expect(availablePairs(c.languages({ zh: true, uz: {}, kid: true })).map((p) => p.pair_id)).toEqual(["ru-en"]);
    expect(c.languages({ uz: {}, kid: true }).pairs.map((p) => p.pair_id)).not.toContain("ru-uz");
  });
  it("the language of the options: Uzbek words — uz-Latn; translations — ru with the Uzbek interface (К5), none with the Russian one", () => {
    expect(optionsLang("en_choice", "uz")).toBe("uz-Latn");
    expect(optionsLang("gap_fill", "uz", "uz")).toBe("uz-Latn");
    expect(optionsLang("meaning_choice", "uz", "uz")).toBe("ru");
    expect(optionsLang("meaning_choice", "uz", "ru")).toBeUndefined();
    // English and Chinese — as before
    expect(optionsLang("en_choice", "en", "uz")).toBe("en");
    expect(optionsLang("meaning_choice", "en", "uz")).toBeUndefined();
    expect(optionsLang("hanzi_choice", "zh", "uz")).toBe("zh-Hans");
    expect(reviewOptionsLang({ type: "listen_choice", lang: "uz" })).toBe("uz-Latn");
    expect(reviewOptionsLang({ type: "meaning_choice", lang: "uz" }, "uz")).toBe("ru");
    expect(reviewOptionsLang({ type: "meaning_choice" }, "uz")).toBeUndefined();
    expect(reviewOptionsLang({ type: "listen_choice" })).toBe("en");
  });
});

describe("texts of the interface that name the studied language (byTarget, i18n)", () => {
  it("`key.uz` for Uzbek when it exists, the key itself otherwise; English never; Chinese as before", () => {
    expect(byTarget("ob.goal.title", "uz")).toBe("ob.goal.title.uz");
    expect(byTarget("rv.typed.instr", "uz")).toBe("rv.typed.instr.uz");
    expect(byTarget("ob.goal.title", "zh")).toBe("ob.goal.title.zh");
    expect(byTarget("ob.goal.title", "en")).toBe("ob.goal.title");
    expect(byTarget("rv.typed.instr", "zh")).toBe("rv.typed.instr");
    expect(byTarget("ob.goal.title", "kk")).toBe("ob.goal.title");
    expect(translate("ru", byTarget("ob.goal.title", "uz"))).toBe("Зачем вам узбекский?");
    expect(translate("uz", "lang.uz")).toBe("Oʻzbek tili");
  });
  it("ru.uz / uz.uz: the same keys, Uzbek in the canon of apostrophes (ʻ U+02BB after o/g, no ASCII), no Cyrillic, never empty", () => {
    expect(Object.keys(uzUz).sort()).toEqual(Object.keys(ruUz).sort());
    for (const [k, v] of Object.entries(uzUz)) {
      expect(v.trim(), k).not.toBe("");
      expect(/[Ѐ-ӿ]/.test(v), `${k}: ${v}`).toBe(false);
      expect(/['‘’`´]/.test(v), `${k}: ${v}`).toBe(false);
      expect(/[oOgG]ʼ/.test(v), `${k}: ${v}`).toBe(false);
    }
    for (const k of Object.keys(ruUz)) expect(DICTS.uz[k as keyof typeof DICTS.uz], k).toBe(uzUz[k as keyof typeof uzUz]);
  });
  it("422 ANSWER_INVALID {reason: script} — «пишите латиницей»; other ANSWER_INVALID — as before", () => {
    const t = (k: Parameters<typeof translate>[1], v?: Record<string, string | number>) => translate("ru", k, v);
    expect(errorText(new ApiError(422, "ANSWER_INVALID", "x", { field: "text", reason: "script" }), t, String)).toBe("Ответ не принят: пишите латиницей.");
    expect(errorText(new ApiError(422, "ANSWER_INVALID", "x", { field: "text" }), t, String)).toBe(translate("ru", "err.ANSWER_INVALID"));
  });
});

describe("the input of Uzbek: the keys oʻ gʻ ʼ, the Latin hint (К4, К8)", () => {
  it("the keys are the canon of @tilhero/contracts/uz", () => {
    expect(UZ_KEYS).toEqual([`o${OKINA}`, `g${OKINA}`, TUTUK]);
    expect(UZ_KEYS.join("")).toBe("oʻgʻʼ");
  });
  it("insertAt: at the caret, over the selection, never beyond the limit of the field", () => {
    expect(insertAt("yq", "oʻ", 1, 1)).toEqual({ value: "yoʻq", caret: 3 });
    expect(insertAt("ogil", "oʻ", 0, 1)).toEqual({ value: "oʻgil", caret: 2 });
    expect(insertAt("abc", "ʼ", 9, 9)).toEqual({ value: "abcʼ", caret: 4 });
    expect(insertAt("abcd", "oʻ", 4, 4, 5)).toEqual({ value: "abcd", caret: 4 });
  });
  it("notLatin: Cyrillic or characters — yes; Latin with any apostrophe, digits, punctuation — no", () => {
    expect(notLatin("йўқ")).toBe(true);
    expect(notLatin("salom дўст")).toBe(true);
    expect(notLatin("你好")).toBe(true);
    for (const s of ["oʻgʻil", "o'g'il", "san’at", "Mening ismim Aziz, 25 yosh!", ""]) expect(notLatin(s), s).toBe(false);
  });

  function Field({ initial = "", max }: { initial?: string; max?: number }) {
    const ref = useRef<HTMLInputElement>(null);
    const [v, setV] = useState(initial);
    return (
      <I18nProvider initial="ru">
        <input ref={ref} data-testid="in" value={v} onChange={(e) => setV(e.target.value)} maxLength={max} />
        <UzKeys field={ref} value={v} onChange={setV} maxLength={max} />
      </I18nProvider>
    );
  }

  it("UzKeys: «Вставить oʻ» for a reader; the canon goes into the caret position, the field keeps the focus", async () => {
    const user = userEvent.setup();
    render(<Field />);
    const input = screen.getByTestId("in") as HTMLInputElement;
    expect(screen.getByRole("group", { name: "Буквы узбекского" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Вставить oʻ" })).toHaveAttribute("lang", "uz-Latn");
    await user.click(input);
    await user.keyboard("yq");
    await user.keyboard("{ArrowLeft}");
    await user.click(screen.getByRole("button", { name: "Вставить oʻ" }));
    expect(input.value).toBe("yoʻq");
    expect(document.activeElement).toBe(input);
    expect(input.selectionStart).toBe(3);
    // not focused — at the end
    input.blur();
    await user.click(screen.getByRole("button", { name: "Вставить ʼ" }));
    expect(input.value).toBe("yoʻqʼ");
    expect(input.value.normalize("NFC")).toContain("ʻ");
  });
  it("UzKeys: the limit of the field is kept", async () => {
    const user = userEvent.setup();
    render(<Field initial="abcd" max={5} />);
    await user.click(screen.getByRole("button", { name: "Вставить gʻ" }));
    expect((screen.getByTestId("in") as HTMLInputElement).value).toBe("abcd");
  });
  it("the mock compares as memory: any apostrophe, any case — correct; a left-out apostrophe — almost", () => {
    expect(compareTypedUz("O'G'IL", ["oʻgʻil"])).toBe("correct");
    expect(compareTypedUz("o`g’il", ["oʻgʻil"])).toBe("correct");
    expect(compareTypedUz("ogil", ["oʻgʻil"])).toBe("almost");
    expect(compareTypedUz("qiz", ["oʻgʻil"])).toBe("incorrect");
  });
});

/* ================================================================ the voice (К7) */

describe("the voice of Uzbek (К7, AT-136)", () => {
  it("the device voice: uz-UZ / uz-Latn-UZ, never the Cyrillic one; uz-UZ-m — the same device voice", () => {
    const voices = [
      { lang: "en-GB", name: "UK" },
      { lang: "uz-Cyrl-UZ", name: "Cyrillic" },
      { lang: "uz_UZ", name: "Uzbek" },
    ];
    expect(pickUzbekVoice(voices)?.name).toBe("Uzbek");
    expect(pickVoice(voices, "uz-UZ-m")?.name).toBe("Uzbek");
    expect(pickVoice([{ lang: "en-GB", name: "UK" }], "uz-UZ")).toBeNull();
    expect(pickVoice([{ lang: "uz-Cyrl", name: "C" }], "uz-UZ")).toBeNull();
    expect(pickVoice(voices, "en-GB")?.name).toBe("UK");
    expect(deviceLangOf("uz-UZ-m")).toBe("uz-UZ");
    expect(isUzVariant("uz-UZ")).toBe(true);
    expect(isUzVariant("zh-CN")).toBe(false);
  });
  it("the mode: English and Chinese — server always; Uzbek — server by the pair, else the device voice or none", () => {
    expect(speechModeOf("en-GB", null, false)).toBe("server");
    expect(speechModeOf("zh-CN", null, false)).toBe("server");
    expect(speechModeOf("uz-UZ", "server", false)).toBe("server");
    expect(speechModeOf("uz-UZ", "server", false, true)).toBe("none");
    expect(speechModeOf("uz-UZ", "server", true, true)).toBe("device");
    expect(speechModeOf("uz-UZ", null, undefined)).toBe("checking");
    expect(speechModeOf("uz-UZ", null, true)).toBe("device");
    expect(speechModeOf("uz-UZ-m", "device", false)).toBe("none");
    // the voice of the uz pair: the field of «Мои языки»; the BFF before sprint 11 (no field) — server
    const c = new MockContent();
    expect(uzPairVoice(c.languages({ uz: {} }))).toBeNull();
    expect(uzPairVoice(c.languages({ uz: { voice: "server" } }))).toBe("server");
    expect(uzPairVoice(c.languages({}))).toBe("server");
    expect(uzPairVoice(null)).toBe("server");
  });
  it("503 of tts (VOICE_UNAVAILABLE / VOICE_NOT_PREPARED) or no voice anywhere — Uzbek stays silent (no toast); other errors and languages — as before", () => {
    expect(quietSpeechFailure("uz-UZ", new ApiError(503, "VOICE_NOT_PREPARED", "x", { variant: "uz-UZ" }))).toBe(true);
    expect(quietSpeechFailure("uz-UZ-m", new SpeechUnavailableError())).toBe(true);
    expect(quietSpeechFailure("uz-UZ", new ApiError(429, "RATE_LIMITED", "x"))).toBe(false);
    expect(quietSpeechFailure("en-GB", new SpeechUnavailableError())).toBe(false);
  });
  it("the player: device only — the BFF is not asked, the device voice speaks; 503 VOICE_UNAVAILABLE — the device fallback", async () => {
    const audio: AudioLike = { src: "", play: () => Promise.resolve(), pause: () => undefined, addEventListener: () => undefined, removeEventListener: () => undefined };
    const spoken: string[] = [];
    const player = createSpeechPlayer({
      createAudio: () => audio,
      createObjectURL: () => "blob:x",
      revokeObjectURL: () => undefined,
      device: {
        voice: async () => ({ lang: "uz-UZ", name: "Uzbek" }) as SpeechSynthesisVoice,
        speak: async (text, o) => {
          spoken.push(`${text}|${o.variant}`);
          o.onStart();
          return true;
        },
        stop: () => undefined,
      },
    });
    const source = vi.fn(async () => {
      throw new ApiError(503, "VOICE_UNAVAILABLE", "x", { variant: "uz-UZ" });
    });
    player.setSource(source);
    await player.playSpeech("salom", "uz-UZ", { deviceOnly: true });
    expect(source).not.toHaveBeenCalled();
    expect(spoken).toEqual(["salom|uz-UZ"]);
    await player.playSpeech("rahmat", "uz-UZ-m");
    expect(source).toHaveBeenCalledTimes(1);
    expect(spoken).toEqual(["salom|uz-UZ", "rahmat|uz-UZ-m"]);
  });

  function appWith(langs: MyLanguagesData | null): AppCtx {
    return { langs } as unknown as AppCtx;
  }
  it("«Послушать» of Uzbek: the pair without the server voice and no device voice (jsdom) — no button; with server — the button", async () => {
    const c = new MockContent();
    const { rerender } = render(
      <I18nProvider initial="ru">
        <AppProvider value={appWith(c.languages({ uz: {} }))}>
          <SpeakButton text="salom" voice="uz-UZ" testId="sp-uz" />
          <SpeakButton text="hello" voice="en-GB" testId="sp-en" />
        </AppProvider>
      </I18nProvider>,
    );
    await waitFor(() => expect(screen.queryByTestId("sp-uz")).toBeNull());
    // English is not touched (К7 is about the pair of Uzbek)
    expect(screen.getByTestId("sp-en")).toBeInTheDocument();
    rerender(
      <I18nProvider initial="ru">
        <AppProvider value={appWith(c.languages({ uz: { voice: "server" } }))}>
          <SpeakButton text="salom" voice="uz-UZ" testId="sp-uz" />
        </AppProvider>
      </I18nProvider>,
    );
    expect(screen.getByTestId("sp-uz")).toBeInTheDocument();
  });
});

/* ================================================================ F11-1: Uzbek that cannot sound */

describe("F11-1: a failure of the Uzbek voice — per phrase, back after a pause, «на слух» as text", () => {
  const uzServer = () => ({ langs: new MockContent().languages({ uz: { voice: "server" } }) }) as unknown as AppCtx;
  const notPrepared = () => new SpeechUnavailableError(undefined, new ApiError(503, "VOICE_NOT_PREPARED", "x", { variant: "uz-UZ" }));
  const voiceOff = () => new SpeechUnavailableError(undefined, new ApiError(503, "VOICE_UNAVAILABLE", "x", { variant: "uz-UZ" }));
  beforeAll(() => {
    // jsdom has no media playback: the shared audio element of the app (the player runs as is and creates it here)
    // stays quiet in the next suites of this file too (restoreMocks would bring jsdom's «not implemented» back)
    HTMLMediaElement.prototype.play = () => Promise.resolve();
    HTMLMediaElement.prototype.pause = () => undefined;
  });
  beforeEach(() => {
    // jsdom: no object URLs
    vi.stubGlobal("URL", Object.assign(Object.create(URL), URL, { createObjectURL: () => "blob:uz", revokeObjectURL: () => undefined }));
  });
  afterEach(() => {
    setSpeechSource(null);
  });
  const speak = (texts: string[]) => (
    <I18nProvider initial="ru">
      <AppProvider value={uzServer()}>
        {texts.map((x) => (
          <SpeakButton key={x} text={x} voice="uz-UZ" testId={`sp-${x}`} />
        ))}
      </AppProvider>
    </I18nProvider>
  );

  it("what a failure means: VOICE_NOT_PREPARED — one phrase; the voice off, the BFF, the network — the voice; the file did not start — nothing", () => {
    expect(speechFailureOf(notPrepared())).toBe("phrase");
    expect(speechFailureOf(new ApiError(503, "VOICE_NOT_PREPARED", "x"))).toBe("phrase");
    expect(speechFailureOf(voiceOff())).toBe("language");
    expect(speechFailureOf(new SpeechUnavailableError(undefined, new ApiError(503, "SPEECH_UNAVAILABLE", "x", { service: "tts" })))).toBe("language");
    expect(speechFailureOf(new SpeechUnavailableError(undefined, new ApiError(0, "NETWORK", "x")))).toBe("language");
    expect(speechFailureOf(new SpeechUnavailableError())).toBe("language");
    expect(speechFailureOf(new SpeechUnavailableError(undefined, new AudioPlaybackError()))).toBe("again");
    // autoplay refused without a gesture (iOS): nothing is marked, the caller may say «недоступно» as for English
    expect(quietSpeechFailure("uz-UZ", new SpeechUnavailableError(undefined, new AudioPlaybackError()), "salom")).toBe(false);
  });

  it("a 503 of the voice (VOICE_UNAVAILABLE, VOICE_NOT_PREPARED) is not «Нет связи»: the BFF answers, one voice is off", async () => {
    const seen: boolean[] = [];
    for (const code of ["VOICE_UNAVAILABLE", "VOICE_NOT_PREPARED", "UPSTREAM_GONE"]) {
      const fetchImpl = (async () =>
        new Response(JSON.stringify({ code, message: "x", trace_id: "t", details: { variant: "uz-UZ" } }), { status: 503, headers: { "content-type": "application/json" } })) as typeof fetch;
      const client = new ApiClient({ baseUrl: "", fetchImpl, storage: null, timezone: () => "Asia/Tashkent", hooks: { onConnectivity: (ok) => void seen.push(ok) } });
      await expect(client.blob("/v1/speech", { body: { text: "salom", variant: "uz-UZ", speed: "normal" } }, "POST")).rejects.toMatchObject({ status: 503, code });
    }
    // an unknown 503 — still the banner (as before)
    expect(seen).toEqual([true, true, false]);
  });

  it("the player keeps the reason: 503 VOICE_NOT_PREPARED and no device voice → SpeechUnavailableError with the ApiError", async () => {
    const audio: AudioLike = { src: "", play: () => Promise.resolve(), pause: () => undefined, addEventListener: () => undefined, removeEventListener: () => undefined };
    const player = createSpeechPlayer({
      createAudio: () => audio,
      createObjectURL: () => "blob:x",
      revokeObjectURL: () => undefined,
      device: { voice: async () => null, speak: async () => false, stop: () => undefined },
    });
    player.setSource(async () => {
      throw new ApiError(503, "VOICE_NOT_PREPARED", "x", { variant: "uz-UZ" });
    });
    const e: unknown = await player.playSpeech("rahmat", "uz-UZ").then(() => null, (x: unknown) => x);
    expect(e).toBeInstanceOf(SpeechUnavailableError);
    expect((e as SpeechUnavailableError).reason).toMatchObject({ status: 503, code: "VOICE_NOT_PREPARED" });
    expect(speechFailureOf(e)).toBe("phrase");
  });

  it("VOICE_NOT_PREPARED of one phrase hides only its button; the other phrases keep theirs", async () => {
    render(speak(["salom", "rahmat"]));
    expect(screen.getByTestId("sp-salom")).toBeInTheDocument();
    act(() => {
      expect(quietSpeechFailure("uz-UZ", notPrepared(), "rahmat")).toBe(true);
    });
    await waitFor(() => expect(screen.queryByTestId("sp-rahmat")).toBeNull());
    expect(screen.getByTestId("sp-salom")).toBeInTheDocument();
  });

  it("the voice off: the buttons go — not until the restart: after the pause one quiet probe, the pause doubles; the server answers — they come back", async () => {
    let now = 1_000_000;
    resetSpeechModes(() => now);
    const source = vi.fn(async (_req: unknown, _o: { quiet: boolean }): Promise<Blob> => {
      throw new ApiError(503, "VOICE_UNAVAILABLE", "x", { variant: "uz-UZ" });
    });
    setSpeechSource(source);
    const { rerender } = render(<div key="a">{speak(["salom"])}</div>);
    await act(async () => undefined); // the prefetch of the button (the server mode)
    act(() => {
      expect(quietSpeechFailure("uz-UZ", voiceOff(), "salom")).toBe(true);
    });
    await waitFor(() => expect(screen.queryByTestId("sp-salom")).toBeNull());
    source.mockClear();
    // the next screen within the pause: no request
    rerender(<div key="b">{speak(["salom", "yoʻq"])}</div>);
    await act(async () => undefined);
    expect(screen.queryByTestId("sp-yoʻq")).toBeNull();
    expect(source).not.toHaveBeenCalled();
    // the pause is over, the voice is still off: one quiet probe per phrase, the buttons stay hidden
    now += PROBE_FIRST_MS;
    rerender(<div key="c">{speak(["salom"])}</div>);
    await waitFor(() => expect(source).toHaveBeenCalledTimes(1));
    expect(source.mock.calls[0]![1]).toEqual({ quiet: true });
    await act(async () => undefined);
    expect(screen.queryByTestId("sp-salom")).toBeNull();
    // the pause doubled: a minute later — no probe yet
    now += PROBE_FIRST_MS;
    rerender(<div key="d">{speak(["salom"])}</div>);
    await act(async () => undefined);
    expect(source).toHaveBeenCalledTimes(1);
    // the voice is back: the probe brings the buttons back (the sound is in the cache — the tap plays at once)
    now += PROBE_FIRST_MS;
    source.mockImplementation(async () => new Blob(["mp3"], { type: "audio/mpeg" }));
    rerender(<div key="e">{speak(["salom", "rahmat"])}</div>);
    expect(await screen.findByTestId("sp-salom")).toBeInTheDocument();
    expect(await screen.findByTestId("sp-rahmat")).toBeInTheDocument();
  });

  it("a step «на слух» when the voice fails mid-lesson and the device has none: the phrase as text with a note — not «Послушать ещё раз» without a button", async () => {
    setSpeechSource(async () => {
      throw new ApiError(503, "VOICE_UNAVAILABLE", "x", { variant: "uz-UZ" });
    });
    render(
      <I18nProvider initial="ru">
        <AppProvider value={uzServer()}>
          <ListenPrompt text="salom" kid={false} voice="uz-UZ" target="uz" />
        </AppProvider>
      </I18nProvider>,
    );
    // the autoplay asks the server (503), the device has no Uzbek voice → the text
    const box = await screen.findByTestId("pl-listen-text");
    expect(box).toHaveAttribute("role", "note");
    expect(box).toHaveTextContent("Озвучка сейчас недоступна");
    expect(within(box).getByTestId("pl-listen-text-phrase")).toHaveTextContent("salom");
    expect(within(box).getByTestId("pl-listen-text-phrase")).toHaveAttribute("lang", "uz-Latn");
    expect(screen.queryByTestId("pl-listen-again")).toBeNull();
    expect(screen.queryByText("Послушать ещё раз")).toBeNull();
  });

  it("a step «на слух» of a phrase that is not prepared (the voice works): the text for it alone; Uzbek UI — the note in Uzbek", async () => {
    act(() => {
      quietSpeechFailure("uz-UZ", notPrepared(), "salom");
    });
    render(
      <I18nProvider initial="uz">
        <AppProvider value={uzServer()}>
          <ListenPrompt text="salom" kid={false} voice="uz-UZ" target="uz" />
          <SpeakButton text="rahmat" voice="uz-UZ" testId="sp-rahmat" />
        </AppProvider>
      </I18nProvider>,
    );
    const box = await screen.findByTestId("pl-listen-text");
    expect(box).toHaveTextContent(translate("uz", "mc.listen.noVoice"));
    expect(box).not.toHaveTextContent(CYR_RE);
    expect(screen.getByTestId("sp-rahmat")).toBeInTheDocument();
  });
});

/* ================================================================ К5: the content of ru-uz in Russian */

describe("К5: the content of ru-uz with the Uzbek interface (AT-135)", () => {
  it("Lc: the empty `uz` — the Russian text with lang=ru; a filled `uz` or the Russian interface — as before (no wrapper)", () => {
    const { container, rerender } = render(<I18nProvider initial="uz"><p data-testid="p"><Lc v={RU("спасибо")} /></p></I18nProvider>);
    expect(screen.getByTestId("p")).toHaveTextContent("спасибо");
    expect(container.querySelector('[lang="ru"]')).toHaveTextContent("спасибо");
    rerender(<I18nProvider initial="uz"><p data-testid="p"><Lc v={{ ru: "спасибо", uz: "rahmat" }} /></p></I18nProvider>);
    expect(screen.getByTestId("p").innerHTML).toBe("rahmat");
    cleanup();
    render(<I18nProvider initial="ru"><p data-testid="p"><Lc v={RU("спасибо")} /></p></I18nProvider>);
    expect(screen.getByTestId("p").innerHTML).toBe("спасибо");
    expect(fallbackLang("uz", RU("x"))).toBe("ru");
    expect(fallbackLang("uz", { ru: "", uz: "" })).toBeUndefined();
    expect(fallbackLang("ru", RU("x"))).toBeUndefined();
  });

  const PLAN: LearningPlan = {
    learner_id: ME, goal: "travel", level_self: "zero", topics: [], ui_lang: "uz", explain_lang: "ru", course_pair: "ru-uz",
    schedule: { preset: "daily", days: [1, 2, 3, 4, 5, 6, 7], preferred_time: "19:00", duration_min: 20, reminders_enabled: true, timezone: "Asia/Tashkent" },
    onboarding_completed_at: "2026-11-10T08:00:00Z", updated_at: "2026-11-10T08:00:00Z", version: 1,
  };
  function server() {
    const lessons = new MockLessons({}, { self: ME });
    const memory = new MockMemory({}, lessons, { self: ME });
    const calls: Array<{ key: string; body: unknown }> = [];
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://x");
      const method = init?.method ?? "GET";
      const key = `${method} ${url.pathname}`;
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      const headers: Record<string, string> = {};
      for (const [k, v] of Object.entries((init?.headers ?? {}) as Record<string, string>)) headers[k.toLowerCase()] = v;
      calls.push({ key, body });
      const json = (b: unknown, status = 200) => new Response(b === undefined || status === 204 ? null : JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
      const res =
        memory.handle(method, url.pathname, url.searchParams, body ?? {}, headers, { owner: ME, kid: false, lang: "uz", account: { age_band: "18+", guardian_consent: "not_required" }, purposes: [], childVoice: () => null, setChildVoice: () => null, raw: null, pair: "ru-uz" }) ??
        lessons.handle(method, url.pathname, url.searchParams, body ?? {}, headers, { owner: ME, kids: false, pair: "ru-uz" });
      if (res) return res.code ? json({ code: res.code, message: res.code, trace_id: "t", details: res.details ?? {} }, res.status) : json(res.body, res.status);
      return json({ code: "NOT_FOUND", message: "x", trace_id: "t", details: {} }, 404);
    }) as typeof fetch;
    return { lessons, calls, bff: createBff(new ApiClient({ baseUrl: "", fetchImpl, storage: null, timezone: () => "Asia/Tashkent" })) };
  }
  function Shell({ s, sessionId }: { s: ReturnType<typeof server>; sessionId: string }) {
    const nav = useNav({ tab: "lessons", stack: [{ name: "player", sessionId }] });
    const ctx = {
      bff: s.bff, session: { learner: { learner_id: ME, kind: "self", age_band: "18+" }, account: { user_id: ME, age_band: "18+" } } as unknown as SessionResponse,
      applySession: async () => undefined, syncProfile: () => undefined, patchSession: () => undefined, plan: PLAN, setPlan: () => undefined, reloadPlan: async () => PLAN,
      langs: new MockContent().languages({ uz: {}, active: "ru-uz" }), reloadLangs: async () => null, config: FALLBACK_CONFIG, nav, unread: 0, setUnread: () => undefined,
      refreshUnread: () => undefined, openLink: () => undefined, endSession: () => undefined, deviceTz: "Asia/Tashkent", online: true,
    } as AppCtx;
    return (
      <AppProvider value={ctx}>
        <div className="app"><LessonPlayer sessionId={sessionId} /><PopupHost /><ToastHost /></div>
      </AppProvider>
    );
  }

  it("a lesson of ru-uz in the Uzbek interface: the words uz-Latn, the translations and instructions in Russian (lang=ru), the buttons in Uzbek; no empty string; no «Послушать» without a voice", async () => {
    const user = userEvent.setup();
    const s = server();
    const started = s.lessons.handle("POST", `/v1/lessons/${UZ_LESSON}/sessions`, new URLSearchParams(), {}, { "idempotency-key": crypto.randomUUID() }, { owner: ME, kids: false, pair: "ru-uz" });
    const id = (started!.body as LessonSession).session_id;
    render(<I18nProvider initial="uz"><Shell s={s} sessionId={id} /></I18nProvider>);
    const intro = await screen.findByTestId("pl-word-intro");
    expect(within(intro).getByTestId("pl-word-text-uz-kw-3")).toHaveAttribute("lang", "uz-Latn");
    const gloss = within(screen.getByTestId("pl-word-uz-kw-2")).getByText("спасибо");
    expect(gloss).toHaveAttribute("lang", "ru");
    await waitFor(() => expect(screen.queryByTestId("pl-speak-uz-kw-1")).toBeNull());
    expect(screen.getByTestId("pl-next")).toHaveTextContent(translate("uz", "mc.intro.next"));
    await user.click(screen.getByTestId("pl-next"));
    const item = await screen.findByTestId("pl-item-meaning_choice");
    expect(within(item).getByText("Выберите перевод")).toHaveAttribute("lang", "ru");
    expect(item.querySelector(".opts")).toHaveAttribute("lang", "ru");
    expect(screen.getByTestId("pl-opt-1")).toHaveTextContent("спасибо");
    const texts = [...item.querySelectorAll(".lp-instr, .opt .t, .lp-q")].map((e) => (e.textContent ?? "").trim());
    expect(texts.length).toBeGreaterThan(3);
    expect(texts.filter((x) => !x)).toEqual([]);
    // no «на слух» without the server voice of the pair (the plan of the session)
    await user.click(screen.getByTestId("pl-opt-1"));
    await user.click(screen.getByTestId("pl-answer"));
    await user.click(await screen.findByTestId("pl-next"));
    expect(await screen.findByTestId("pl-item-en_choice")).toBeInTheDocument();
    expect(screen.getByTestId("pl-item-en_choice").querySelector(".opts")).toHaveAttribute("lang", "uz-Latn");
  });
});

/* ================================================================ diagnostics: the language of the item by the pair */

describe("the placement test of ru-uz: the language and the voice of the item by the pair of the test", () => {
  const item: DiagnosticItem = {
    item_id: "uz-a1-l1", area: "listening", type: "listen_choice", instruction: RU("Послушайте и выберите перевод"), prompt_en: "Nima eshitdingiz?",
    passage_en: null, audio_text_en: "Rahmat, yaxshi.", options: ["Спасибо, хорошо.", "Привет!", "Пока."], position: 3,
  };
  it("Latin text of the item — uz-Latn by the pair (not by its letters); no server voice, no device voice — listening reported unavailable at once", async () => {
    const onUnavailable = vi.fn();
    render(
      <I18nProvider initial="uz">
        <AppProvider value={{ langs: new MockContent().languages({ uz: {} }) } as unknown as AppCtx}>
          <DiagItemView item={item} kid={false} busy={false} listenBlocked={false} onListenUnavailable={onUnavailable} draft={null} onDraft={() => undefined} target="uz" />
        </AppProvider>
      </I18nProvider>,
    );
    expect(screen.getByTestId("dx-prompt").querySelector('[lang="uz-Latn"]')).toHaveTextContent("Nima eshitdingiz?");
    expect(screen.getByText("Послушайте и выберите перевод")).toHaveAttribute("lang", "ru");
    await waitFor(() => expect(onUnavailable).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId("dx-listen-blocked")).toBeInTheDocument();
  });
  it("with the server voice of the pair — the listening button (the voice uz-UZ)", async () => {
    render(
      <I18nProvider initial="ru">
        <AppProvider value={{ langs: new MockContent().languages({ uz: { voice: "server" } }) } as unknown as AppCtx}>
          <DiagItemView item={item} kid={false} busy={false} listenBlocked={false} onListenUnavailable={() => undefined} draft={null} onDraft={() => undefined} target="uz" />
        </AppProvider>
      </I18nProvider>,
    );
    expect(await screen.findByTestId("dx-listen-play")).toBeInTheDocument();
    await act(async () => undefined);
  });
});
