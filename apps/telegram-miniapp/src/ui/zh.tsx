import { useSyncExternalStore, type ReactNode } from "react";
import { getShowPinyin, pinyinShown, setShowPinyin, subscribeShowPinyin, textLangOf, type Target } from "../domain/zh";
import { useI18n } from "../i18n";
import { useApp } from "../state/app";
import { Btn, cx, ToggleRow } from "./kit";
// characters inside a Russian / Uzbek text — its own module (no app state): the sheets of ui/overlays use it too
export { zhInline } from "./han";

/**
 * Sprint 10: a text in the studied language (К18, INTERNAL_API §8). English — `<span lang="en">` as before. Chinese —
 * characters with `lang="zh-Hans"` (system CJK fonts: PingFang SC, Noto Sans CJK SC, Microsoft YaHei) and the pinyin
 * line above them (the interface font: Onest has every tone mark — checked on its latin-ext subset) when the switch
 * «Показывать пиньинь» is on or the item is easy. `pinyin = null` is never shown (it is the answer of the item).
 */

/** The switch «Показывать пиньинь» of this device. */
export function useShowPinyin(): [boolean, (on: boolean) => void] {
  const on = useSyncExternalStore(subscribeShowPinyin, getShowPinyin, getShowPinyin);
  return [on, setShowPinyin];
}

export interface TlProps {
  text: string;
  target: Target;
  pinyin?: string | null;
  /** the easy mode of the item: pinyin is shown even with the switch off (AT-119) */
  easy?: boolean;
  className?: string;
  /** characters and pinyin centred (a big word) */
  center?: boolean;
  /** replaces the text (a gap «…» drawn inside) — still in the studied language */
  children?: ReactNode;
  testId?: string;
}

/** Text in the studied language with its pinyin (Chinese) — inline; the pinyin goes above the characters. */
export function Tl({ text, target, pinyin, easy, className, center, children, testId }: TlProps) {
  const [pref] = useShowPinyin();
  if (target !== "zh") {
    // English — `en` as before; sprint 11: Uzbek — `uz-Latn`
    return (
      <span className={className} lang={textLangOf(target)} data-testid={testId}>
        {children ?? text}
      </span>
    );
  }
  const shown = pinyinShown(pinyin, pref, easy);
  return (
    <span className={cx("tl-zh", center && "center", className)} data-testid={testId}>
      {shown ? (
        <span className="py" lang="zh-Latn-pinyin" data-testid={testId ? `${testId}-py` : "pinyin"}>
          {pinyin}
        </span>
      ) : null}
      <span className="hz" lang={textLangOf(target)}>
        {children ?? text}
      </span>
    </span>
  );
}

/** Pinyin as an option or an answer (tone_choice, pinyin_choice): Latin with tone marks, the interface font. */
export function Py({ text, className }: { text: string; className?: string }) {
  return (
    <span className={cx("py-opt", className)} lang="zh-Latn-pinyin">
      {text}
    </span>
  );
}

/** «Показывать пиньинь» — the switch row («Мои языки») or a chip (the player of a Chinese lesson). */
export function PinyinSwitch({ compact }: { compact?: boolean }) {
  const { t } = useI18n();
  const [on, set] = useShowPinyin();
  if (!compact) return <ToggleRow title={t("zh.pinyin.switch")} note={t("zh.pinyin.note")} checked={on} onChange={set} testId="pinyin-switch" />;
  return (
    <button type="button" role="switch" aria-checked={on} className={cx("chip py-chip", on && "on")} onClick={() => set(!on)} data-testid="pinyin-switch">
      <span lang="zh-Latn-pinyin" aria-hidden="true">pīnyīn</span>
      <span className="sr">{t("zh.pinyin.switch")}</span>
    </button>
  );
}

/** Sprint 10: a section that exists only for English (duels, pair lessons, media, reading) while another language is
 *  studied — «Пока только для английского» and how to get there. */
export function EnglishOnly({ testId }: { testId?: string }) {
  const { t } = useI18n();
  const { nav } = useApp();
  const id = testId ?? "en-only";
  return (
    <div className="card notice" role="note" data-testid={id}>
      <span className="glyph-mini" aria-hidden="true">Aa</span>
      <div className="stack tight">
        <b>{t("zh.only.en")}</b>
        <p className="sub ink">{t("zh.only.enNote")}</p>
        <Btn variant="link" onClick={() => nav.push({ name: "languages" })} data-testid={`${id}-langs`}>{t("langs.title")}</Btn>
      </div>
    </div>
  );
}
