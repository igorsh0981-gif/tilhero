/**
 * The whole dictionary — the core and every section — for the tests (parity of RU and EN, every key used exists) and
 * for the unit tests of screens (test/setup.ts registers all sections). The app does not import this module: the
 * sections are loaded with their screens (sections.ts); test/i18nSections.test.ts checks the bundle graph.
 */
import { en as enCore } from "./en";
import { enAi } from "./en.ai";
import { enContent } from "./en.content";
import { enGame } from "./en.game";
import { enMemory } from "./en.memory";
import { enMoney } from "./en.money";
import { enSocial } from "./en.social";
import { enWords } from "./en.words";
import { registerSection } from "./index";
import { ru as ruCore, type MessageKey } from "./ru";
import { ruAi } from "./ru.ai";
import { ruContent } from "./ru.content";
import { ruGame } from "./ru.game";
import { ruMemory } from "./ru.memory";
import { ruMoney } from "./ru.money";
import { ruSocial } from "./ru.social";
import { ruWords } from "./ru.words";

/** Section → its RU and EN texts (the same order as before the split: the core wins over a section). */
export const SECTION_DICTS = {
  content: { ru: ruContent, en: enContent },
  ai: { ru: ruAi, en: enAi },
  memory: { ru: ruMemory, en: enMemory },
  game: { ru: ruGame, en: enGame },
  social: { ru: ruSocial, en: enSocial },
  money: { ru: ruMoney, en: enMoney },
  words: { ru: ruWords, en: enWords },
} as const;

export const ru: Record<MessageKey, string> = { ...ruContent, ...ruAi, ...ruMemory, ...ruGame, ...ruSocial, ...ruMoney, ...ruWords, ...ruCore };
export const en: Record<MessageKey, string> = { ...enContent, ...enAi, ...enMemory, ...enGame, ...enSocial, ...enMoney, ...enWords, ...enCore };

export function registerAllSections(): void {
  for (const d of Object.values(SECTION_DICTS)) registerSection(d.ru, d.en);
}
