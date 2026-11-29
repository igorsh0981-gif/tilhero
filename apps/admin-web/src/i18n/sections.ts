/**
 * Sprint 9 (stream T): the dictionaries of the sections of sprints 3–8 are chunks of their own — RU and EN of a section
 * arrive together (the language switch in the header stays synchronous) when a screen that uses them opens. The shell
 * (Shell.tsx) loads the sections of a page together with its code; test/i18nSections.test.ts checks that every key a
 * page can show is in the core or in the sections it loads.
 */
import { registerSection } from "./index";

export type Section = "content" | "ai" | "memory" | "game" | "social" | "money" | "words";
/** sprint 9: + words («Наборы слов», «Сложность» of a lesson, «Проверки уровня», the format of a lesson session) */
export const SECTIONS: readonly Section[] = ["content", "ai", "memory", "game", "social", "money", "words"];

type Pair = [Record<string, string>, Record<string, string>];

const LOADERS: Record<Section, () => Promise<Pair>> = {
  content: () => Promise.all([import("./ru.content").then((m) => m.ruContent), import("./en.content").then((m) => m.enContent)]),
  ai: () => Promise.all([import("./ru.ai").then((m) => m.ruAi), import("./en.ai").then((m) => m.enAi)]),
  memory: () => Promise.all([import("./ru.memory").then((m) => m.ruMemory), import("./en.memory").then((m) => m.enMemory)]),
  game: () => Promise.all([import("./ru.game").then((m) => m.ruGame), import("./en.game").then((m) => m.enGame)]),
  social: () => Promise.all([import("./ru.social").then((m) => m.ruSocial), import("./en.social").then((m) => m.enSocial)]),
  money: () => Promise.all([import("./ru.money").then((m) => m.ruMoney), import("./en.money").then((m) => m.enMoney)]),
  words: () => Promise.all([import("./ru.words").then((m) => m.ruWords), import("./en.words").then((m) => m.enWords)]),
};

const loading = new Map<Section, Promise<void>>();

/** Loads the sections once (a failed load is tried again next time) and merges them into the dictionaries. */
export function loadSections(sections: readonly Section[]): Promise<void> {
  return Promise.all(
    sections.map((s) => {
      let p = loading.get(s);
      if (!p) {
        p = LOADERS[s]().then(([ruPart, enPart]) => registerSection(ruPart, enPart));
        p.catch(() => loading.delete(s));
        loading.set(s, p);
      }
      return p;
    }),
  ).then(() => undefined);
}
