import "@testing-library/jest-dom/vitest";
import { registerAllSections } from "../src/i18n/all";

// sprint 9: the dictionaries of the sections are loaded with their screens in the app (src/i18n/sections.ts); screens
// rendered by the unit tests get them all up front — test/i18nSections.test.ts checks that the app loads what they use
registerAllSections();
