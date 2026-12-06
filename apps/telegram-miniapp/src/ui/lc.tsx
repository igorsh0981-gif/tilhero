import type { Localized } from "@tilhero/contracts/content";
import { useI18n, type Lang } from "../i18n";
import { zhInline } from "./han";

/**
 * Sprint 11 (К5, AT-135; bff.ts «Спринт 11 · поток F»): a text of the content in the interface language. The content of
 * ru-uz is Russian only — its `uz` is empty (a translation into Uzbek would give the answer away): with the Uzbek
 * interface the Russian text is shown (`l()` falls back to `ru`) and marked `lang="ru"` (a screen reader reads it in
 * Russian, the page stays `uz`). With a filled `uz` (English, Chinese) or the Russian interface — the text as before
 * (no wrapper: the English and Chinese paths keep their DOM). Characters inside — `lang="zh-Hans"` (zhInline).
 */
export function Lc({ v }: { v: Localized | null | undefined }) {
  const { lang, l } = useI18n();
  const text = zhInline(l(v));
  return fallbackLang(lang, v) ? <span lang="ru">{text}</span> : <>{text}</>;
}

/** `lang` of a text of the content shown in the fallback language (`ru`), or undefined — in the interface language. */
export function fallbackLang(lang: Lang, v: Localized | null | undefined): "ru" | undefined {
  return v && lang !== "ru" && !v[lang]?.trim() && !!v.ru?.trim() ? "ru" : undefined;
}
