import HanziWriter from "hanzi-writer";
import { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import { Btn } from "../../ui/kit";
import { Sheet } from "../../ui/overlays";
import { hanziUrl } from "../../ui/strokes";
import { Py } from "../../ui/zh";

/**
 * «Как пишется» (К11, AT-120): the stroke order of every character of the word, one after another (Hanzi Writer, MIT;
 * the data — hanzi-writer-data, Arphic Public License, public/hanzi/). A lazy chunk: Hanzi Writer is loaded only when
 * the sheet opens. «Ещё раз» replays. With «reduce motion» the characters are drawn at once; «Ещё раз» still animates.
 */
export function StrokeSheet({ word, pinyin, chars, onClose }: { word: string; pinyin: string | null; chars: string[]; onClose: () => void }) {
  const { t } = useI18n();
  const cells = useRef<Array<HTMLDivElement | null>>([]);
  const writers = useRef<HanziWriter[]>([]);
  const run = useRef(0);
  const [state, setState] = useState<"loading" | "playing" | "done" | "error">("loading");

  const animate = async () => {
    const id = ++run.current;
    setState("playing");
    for (const w of writers.current) w.hideCharacter({ duration: 0 });
    try {
      for (const w of writers.current) {
        if (run.current !== id) return;
        await w.animateCharacter();
      }
      if (run.current === id) setState("done");
    } catch {
      if (run.current === id) setState("error");
    }
  };

  useEffect(() => {
    const css = getComputedStyle(document.documentElement);
    const token = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
    const ink = token("--ink", "#1B2140");
    const line = token("--line", "#E1E6F2");
    const pen = token("--pen", "#3D5AFE");
    const reduce = (() => {
      try {
        return !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      } catch {
        return false;
      }
    })();
    let failed = false;
    writers.current = chars.map((ch, i) =>
      HanziWriter.create(cells.current[i]!, ch, {
        width: 132,
        height: 132,
        padding: 8,
        showOutline: true,
        showCharacter: reduce,
        strokeColor: ink,
        outlineColor: line,
        radicalColor: pen,
        strokeAnimationSpeed: 1,
        delayBetweenStrokes: 180,
        charDataLoader: (c, onLoad, onError) => {
          fetch(hanziUrl(c), { credentials: "omit" })
            .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`hanzi ${r.status}`))))
            .then(onLoad, (e: unknown) => {
              failed = true;
              setState("error");
              onError(e);
            });
        },
      }),
    );
    if (reduce) setState("done");
    else void animate().then(() => (failed ? setState("error") : undefined));
    return () => {
      run.current += 1;
      for (const w of writers.current) {
        try {
          w.cancelQuiz();
        } catch {
          /* nothing to cancel */
        }
      }
      writers.current = [];
      for (const c of cells.current) c?.replaceChildren();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chars.join("")]);

  return (
    <Sheet title={t("zh.strokes.title", { w: word })} onClose={onClose} testId="strokes-sheet">
      <div className="strokes">
        {pinyin ? <Py text={pinyin} className="strokes-py" /> : null}
        <div className="strokes-row" role="img" aria-label={t("zh.strokes.aria", { w: word })} lang="zh-Hans">
          {chars.map((ch, i) => (
            <div key={`${ch}-${i}`} className="strokes-cell" ref={(el) => void (cells.current[i] = el)} data-testid={`strokes-cell-${i}`} data-char={ch} />
          ))}
        </div>
        <p className="strokes-note" role="status" aria-live="polite" data-testid="strokes-status" data-state={state}>
          {state === "error" ? t("zh.strokes.error") : state === "loading" ? t("zh.strokes.loading") : t("zh.strokes.note")}
        </p>
        <div className="duo">
          <Btn variant="secondary" disabled={state === "loading"} onClick={() => void animate()} data-testid="strokes-replay">
            {t("zh.strokes.replay")}
          </Btn>
          <Btn onClick={onClose} data-testid="strokes-close">{t("zh.strokes.close")}</Btn>
        </div>
      </div>
    </Sheet>
  );
}
