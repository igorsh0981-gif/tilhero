import { Suspense, useEffect, useState } from "react";
import { useI18n } from "../../i18n";
import { Icon } from "../../ui/Icon";
import { lazyScreen } from "../../ui/lazy";
import { hanziManifest, strokesAvailable } from "../../ui/strokes";

/** Sprint 10: «Как пишется» — Hanzi Writer in its own chunk (loaded on the first tap). */
const StrokeSheet = lazyScreen(() => import("./StrokeSheet").then((m) => m.StrokeSheet));

/** The characters of the word with stroke data (null — still asking; [] — no button). */
export function useStrokes(chars: readonly string[]): boolean {
  const [ok, setOk] = useState(false);
  const key = chars.join("");
  useEffect(() => {
    let alive = true;
    if (!key) return;
    void hanziManifest().then((have) => {
      if (alive) setOk(strokesAvailable([...key], have));
    });
    return () => {
      alive = false;
    };
  }, [key]);
  return ok;
}

/** «Как пишется» under a Chinese word: the button only when every character has its stroke file (AT-120). */
export function StrokesButton({ word, pinyin, chars, testId }: { word: string; pinyin: string | null; chars: readonly string[]; testId?: string }) {
  const { t } = useI18n();
  const ok = useStrokes(chars);
  const [open, setOpen] = useState(false);
  if (!ok) return null;
  return (
    <>
      {/* the name with the word (F10-5): a list of words is not «Как пишется» ×N for a screen reader */}
      <button type="button" className="lnk speak" onClick={() => setOpen(true)} aria-label={t("zh.strokes.btnAria", { w: word })} data-testid={testId ?? "strokes-btn"}>
        <Icon name="brush" size={18} />
        {t("zh.strokes.btn")}
      </button>
      {open ? (
        <Suspense fallback={null}>
          <StrokeSheet word={word} pinyin={pinyin} chars={[...chars]} onClose={() => setOpen(false)} />
        </Suspense>
      ) : null}
    </>
  );
}

