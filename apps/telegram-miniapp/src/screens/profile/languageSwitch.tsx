import type { ActivePairSessionActive, MyLanguages } from "@tilhero/contracts/bff";
import { useState } from "react";
import { ApiError, errorText } from "../../api/errors";
import { availablePairs, glyphLangOf, targetOfPair, type PairRow } from "../../domain/zh";
import { useI18n, type MessageKey } from "../../i18n";
import { useApp } from "../../state/app";
import { useStudy } from "../../state/study";
import { haptic } from "../../tg";
import { Icon } from "../../ui/Icon";
import { Btn, cx, ErrorLine, Pill } from "../../ui/kit";
import { Sheet, showToast } from "../../ui/overlays";

/**
 * Sprint 10 (К6, AT-117): the switch of the studied language — «Мои языки» and the head of «Уроки» (язык ▾).
 * PUT /v1/languages/active → the plan of the new pair (its own plan, level, lessons, dictionary and reviews; the streak,
 * tils, heroes and the subscription are shared). An unfinished session of the other pair (a lesson — lessons, a review —
 * memory) → 409 SESSION_ACTIVE: «Продолжить занятие» opens it, «Отменить и сменить язык» cancels it and switches.
 */

export const langName = (t: (k: MessageKey) => string, p: Pick<PairRow, "target" | "title">, l: (x: { ru: string; uz: string }) => string): string => {
  const k = `lang.${p.target}` as MessageKey;
  const v = t(k);
  return v === k ? l(p.title) : v;
};

export const langGlyph = (t: (k: MessageKey) => string, target: string): string => {
  const k = `lang.${target}.glyph` as MessageKey;
  const v = t(k);
  return v === k ? target.toUpperCase() : v;
};

const busyOf = (e: unknown): ActivePairSessionActive | null => {
  if (!(e instanceof ApiError) || e.code !== "SESSION_ACTIVE") return null;
  const d = e.details as Partial<ActivePairSessionActive>;
  return typeof d.session_id === "string" ? (d as ActivePairSessionActive) : null;
};

export interface LanguageSwitch {
  /** the pair being switched to (busy button) */
  switching: string | null;
  /** the unfinished session of the other pair (409 SESSION_ACTIVE) and the pair the learner wanted */
  busy: { session: ActivePairSessionActive; to: string } | null;
  error: string | null;
  choose(pairId: string): Promise<boolean>;
  dismiss(): void;
}

export function useLanguageSwitch(onSwitched?: (pairId: string) => void): LanguageSwitch {
  const { bff, setPlan, reloadLangs, langs } = useApp();
  const { t, l, fmt } = useI18n();
  const study = useStudy();
  const [switching, setSwitching] = useState<string | null>(null);
  const [busy, setBusy] = useState<LanguageSwitch["busy"]>(null);
  const [error, setError] = useState<string | null>(null);
  const choose = async (pairId: string): Promise<boolean> => {
    if (pairId === study.pairId) return true;
    setSwitching(pairId);
    setError(null);
    try {
      const r = await bff.setActivePair(pairId);
      setPlan(r.plan);
      void reloadLangs();
      setBusy(null);
      haptic.notify("success");
      const row = langs?.pairs.find((p) => p.pair_id === r.active_pair_id);
      showToast(t("zh.langs.switched", { lang: row ? langName(t, row, l) : t(`lang.${targetOfPair(r.active_pair_id)}` as MessageKey) }));
      onSwitched?.(r.active_pair_id);
      return true;
    } catch (e) {
      const s = busyOf(e);
      if (s) setBusy({ session: s, to: pairId });
      else if (e instanceof ApiError && e.code === "PAIR_NOT_AVAILABLE") setError(t("zh.langs.notAvailable"));
      else setError(errorText(e, t, fmt.mmss));
      return false;
    } finally {
      setSwitching(null);
    }
  };
  return { switching, busy, error, choose, dismiss: () => setBusy(null) };
}

/** 409 SESSION_ACTIVE: finish the session (it opens) or cancel it and switch. */
export function BusySheet({ sw }: { sw: LanguageSwitch }) {
  const { bff, nav } = useApp();
  const { t, l, fmt } = useI18n();
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const b = sw.busy;
  if (!b) return null;
  const s = b.session;
  const open = () => {
    sw.dismiss();
    if (s.source === "review") nav.push({ name: "review", sessionId: s.session_id });
    else nav.push({ name: "player", sessionId: s.session_id });
  };
  const cancelAndSwitch = async () => {
    setCancelling(true);
    setError(null);
    try {
      if (s.source === "review") await bff.cancelReview(s.session_id);
      else await bff.cancelSession(s.session_id);
      await sw.choose(b.to);
    } catch (e) {
      setError(errorText(e, t, fmt.mmss));
    } finally {
      setCancelling(false);
    }
  };
  return (
    <Sheet title={t("zh.busy.title")} onClose={sw.dismiss} testId="lang-busy">
      <p className="sub ink" data-testid="lang-busy-text">
        {s.source === "review" ? t("zh.busy.review") : t("zh.busy.lesson", { title: s.title ? l(s.title) : "" })}
      </p>
      <ErrorLine text={error} />
      <div className="stack tight">
        <Btn onClick={open} data-testid="lang-busy-open">{t("zh.busy.finish")}</Btn>
        <Btn variant="secondary" busy={cancelling} onClick={() => void cancelAndSwitch()} data-testid="lang-busy-cancel">{t("zh.busy.cancel")}</Btn>
        <Btn variant="link" onClick={sw.dismiss} data-testid="lang-busy-stay">{t("zh.busy.stay")}</Btn>
      </div>
    </Sheet>
  );
}

/** One pair of the list: the glyph, the name, the course, what is missing; «Учить» or «Учу сейчас». */
export function PairCard({ p, active, onLearn, switching }: { p: PairRow; active: boolean; onLearn: () => void; switching: boolean }) {
  const { t, l } = useI18n();
  const missing = !p.features.duels || !p.features.media || !p.features.reading;
  const noteKey = `ob.lang.${p.target}.note` as MessageKey;
  const note = t(noteKey) === noteKey ? l(p.title) : t(noteKey);
  return (
    <div className={cx("lang-card", active && "on")} data-testid={`pair-${p.pair_id}`} data-active={active ? "1" : "0"}>
      <div className="lang-top">
        <span className="glyph" aria-hidden="true" lang={glyphLangOf(p.target)}>{langGlyph(t, p.target)}</span>
        <span className="t">
          <b>{langName(t, p, l)}</b>
          <span>{note}</span>
          {/* sprint 11 (К5): the course of ru-uz explains and translates in Russian — with any interface */}
          {p.target === "uz" && p.source === "ru" ? <span data-testid={`pair-${p.pair_id}-ru`}>{t("uz.langs.ruOnly")}</span> : null}
        </span>
        {active ? (
          <Pill tone="ok"><Icon name="check" size={14} stroke={3} />{t("zh.langs.learning")}</Pill>
        ) : (
          <Btn variant="secondary" busy={switching} onClick={onLearn} aria-label={`${t("zh.langs.learn")}: ${langName(t, p, l)}`} data-testid={`pair-${p.pair_id}-learn`}>{t("zh.langs.learn")}</Btn>
        )}
      </div>
      {missing ? <p className="lang-only" data-testid={`pair-${p.pair_id}-only`}>{t("zh.langs.only")}</p> : null}
    </div>
  );
}

/** The head of «Уроки»: «中 Китайский ▾» / «Oʻ Узбекский ▾» when the learner can study more than one language. */
export function LanguageHead() {
  const { langs } = useApp();
  const { t, l } = useI18n();
  const study = useStudy();
  const [open, setOpen] = useState(false);
  const pairs = availablePairs(langs);
  if (pairs.length < 2) return null;
  const row = pairs.find((p) => p.pair_id === study.pairId);
  const name = row ? langName(t, row, l) : t(`lang.${study.target}` as MessageKey);
  return (
    <div className="ls-head">
      <button type="button" className="lang-btn" onClick={() => setOpen(true)} aria-label={t("zh.langs.headAria", { lang: name })} aria-haspopup="dialog" data-testid="lang-head">
        <span className="flag" aria-hidden="true" lang={glyphLangOf(study.target)}>{langGlyph(t, study.target)}</span>
        <span>{name}</span>
        <Icon name="chevron" size={16} stroke={2} className="rot90" />
      </button>
      {open ? <LanguageSheet pairs={pairs} onClose={() => setOpen(false)} /> : null}
    </div>
  );
}

/** «Какой язык учим?» — the available pairs with «Учить» (the head of «Уроки»). */
export function LanguageSheet({ pairs, onClose }: { pairs: MyLanguages["pairs"]; onClose: () => void }) {
  const { nav } = useApp();
  const { t } = useI18n();
  const study = useStudy();
  const sw = useLanguageSwitch(() => onClose());
  if (sw.busy) return <BusySheet sw={sw} />;
  return (
    <Sheet title={t("zh.langs.sheet")} onClose={onClose} testId="lang-sheet">
      <div className="lang-list">
        {pairs.map((p) => (
          <PairCard key={p.pair_id} p={p} active={p.pair_id === study.pairId} switching={sw.switching === p.pair_id} onLearn={() => void sw.choose(p.pair_id)} />
        ))}
      </div>
      <ErrorLine text={sw.error} />
      <Btn
        variant="link"
        onClick={() => {
          onClose();
          nav.push({ name: "languages" });
        }}
        data-testid="lang-sheet-all"
      >
        {t("zh.langs.more")}
      </Btn>
    </Sheet>
  );
}
