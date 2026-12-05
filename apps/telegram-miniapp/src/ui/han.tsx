import { Fragment, type ReactNode } from "react";
import { hanRuns, hasHan } from "../domain/zh";

/**
 * Chinese inside a Russian / Uzbek text of ours (tips, explanations, hints, summaries, «Что нового», «Как пишется 学生»):
 * each run of characters — `<span lang="zh-Hans">` (К18, F10-4): with the `lang` of the page (ru / uz) the system draws
 * them with its CJK fallback, often the Japanese one (other glyphs: 么, 直, 骨, 写 — and the course teaches strokes).
 * No characters — the string itself: the English path keeps its DOM.
 */
export function zhInline(text: string | null | undefined): ReactNode {
  if (!text || !hasHan(text)) return text ?? null;
  return hanRuns(text).map((r, i) =>
    r.han ? (
      <span lang="zh-Hans" key={i}>
        {r.text}
      </span>
    ) : (
      <Fragment key={i}>{r.text}</Fragment>
    ),
  );
}
